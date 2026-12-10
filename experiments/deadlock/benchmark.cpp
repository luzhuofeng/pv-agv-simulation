#include "routing.hpp"

#include <chrono>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {

constexpr double epsilon = 1e-7;
constexpr double speedLimit = 0.8;
constexpr double congestionWindow = 30.0;
constexpr double stallLimit = 900.0;

using Directory = std::filesystem::path;
using Bookings = std::vector<pv::Booking>;
using Rows = std::vector<std::vector<std::string>>;

Rows readTsv(const Directory& path, const std::string& expectedHeader, std::size_t width) {
    std::ifstream input(path);
    std::string line;
    auto stripCr = [](std::string& value) {
        if (!value.empty() && value.back() == '\r') value.pop_back();
    };
    if (!std::getline(input, line)) throw std::runtime_error("Missing input: " + path.string());
    stripCr(line);
    if (line.compare(0, 3, "\xef\xbb\xbf") == 0) line.erase(0, 3);
    if (line != expectedHeader) throw std::runtime_error("Wrong input header: " + path.string());
    Rows rows;
    while (std::getline(input, line)) {
        stripCr(line);
        if (line.empty()) continue;
        std::vector<std::string> row;
        std::size_t begin = 0;
        for (std::size_t end = line.find('\t'); end != std::string::npos;
             end = line.find('\t', begin)) {
            row.push_back(line.substr(begin, end - begin));
            begin = end + 1;
        }
        row.push_back(line.substr(begin));
        if (row.size() != width) throw std::runtime_error("Wrong input row width: " + path.string());
        rows.push_back(std::move(row));
    }
    return rows;
}

int integer(const std::string& value) {
    std::size_t count = 0;
    int result = std::stoi(value, &count);
    if (count != value.size()) throw std::invalid_argument("Expected integer: " + value);
    return result;
}

double number(const std::string& value) {
    std::size_t count = 0;
    double result = std::stod(value, &count);
    if (count != value.size() || !std::isfinite(result)) {
        throw std::invalid_argument("Expected finite number: " + value);
    }
    return result;
}

struct EdgeDetails {
    int track;
    int block;
    double door;
    double length;
};

enum class State { Unreleased, Pending, Active, Finished };

struct Order {
    int id;
    double release;
    int pickup;
    int dropoff;
    double load;
    double unload;
    State state = State::Unreleased;
    double assigned = -1;
    double picked = -1;
    double dropped = -1;
    double finished = -1;
    int vehicle = -1;
};

struct Vehicle {
    int id;
    int node;
    int actualNode = -1;
    int order = -1;
    double idleSince = 0;
    bool busy = false;
};

struct Input {
    pv::Graph graph;
    std::map<std::pair<int, int>, EdgeDetails> edges;
    std::vector<std::vector<int>> equivalentTracks;
    std::map<int, std::vector<int>> blocksByTrack;
    std::vector<Order> orders;
    std::vector<Vehicle> vehicles;
    std::vector<int> waitingNodes;

    bool nodeExists(int node) const {
        return node >= 0 && static_cast<std::size_t>(node) < graph.adj.size();
    }
};

Input load(const Directory& directory) {
    Input input;
    for (const auto& row : readTsv(directory / "nodes.tsv", "node\tx_m\ty_m\tkind", 4)) {
        if (integer(row[0]) != static_cast<int>(input.graph.xy.size())) {
            throw std::runtime_error("Nodes must be numbered consecutively from zero");
        }
        input.graph.xy.emplace_back(number(row[1]), number(row[2]));
        input.graph.adj.emplace_back();
        if (row[3] == "parking" || row[3] == "waiting") {
            input.waitingNodes.push_back(integer(row[0]));
        }
    }
    std::map<int, std::set<int>> tracksByBlock;
    std::map<int, std::pair<int, int>> trackEndpoints;
    for (const auto& row : readTsv(directory / "edges.tsv",
                                  "from_node\tto_node\ttrack\tlength_m\tspeed_m_s\tblock\tdoor_s", 7)) {
        const int from = integer(row[0]);
        const int to = integer(row[1]);
        const int track = integer(row[2]);
        const double length = number(row[3]);
        const double speed = number(row[4]);
        const int block = integer(row[5]);
        const double door = number(row[6]);
        if (!input.nodeExists(from) || !input.nodeExists(to) || from == to ||
            track < 0 || block < -1 || length <= 0 || speed <= 0 || door < 0) {
            throw std::runtime_error("Invalid directed edge");
        }
        const auto endpoints = std::make_pair(std::min(from, to), std::max(from, to));
        if (trackEndpoints.count(track) && trackEndpoints.at(track) != endpoints) {
            throw std::runtime_error("A track must refer to a single physical edge");
        }
        trackEndpoints[track] = endpoints;
        if (!input.edges.emplace(std::make_pair(from, to), EdgeDetails{track, block, door, length}).second) {
            throw std::runtime_error("Duplicate directed edge");
        }
        if (block >= 0) tracksByBlock[block].insert(track);
        input.graph.adj[from].push_back({to, length / std::min(speedLimit, speed) + door, track});
    }
    if (input.edges.empty()) throw std::runtime_error("Map has no traversable edges");
    input.equivalentTracks.resize(static_cast<std::size_t>(trackEndpoints.rbegin()->first) + 1);
    for (const auto& [block, tracks] : tracksByBlock) {
        for (int track : tracks) input.blocksByTrack[track].push_back(block);
    }
    for (const auto& [track, endpoints] : trackEndpoints) {
        std::set<int> equivalent{track};
        for (int block : input.blocksByTrack[track]) {
            const auto& members = tracksByBlock.at(block);
            equivalent.insert(members.begin(), members.end());
        }
        input.equivalentTracks[track] = std::vector<int>(equivalent.begin(), equivalent.end());
    }

    std::set<int> seenOrders;
    for (const auto& row : readTsv(directory / "orders.tsv",
                                  "order\trelease_s\tpickup\tdropoff\tload_s\tunload_s", 6)) {
        Order order{integer(row[0]), number(row[1]), integer(row[2]), integer(row[3]),
                    number(row[4]), number(row[5])};
        if (order.id < 0 || !seenOrders.insert(order.id).second || !input.nodeExists(order.pickup) ||
            !input.nodeExists(order.dropoff) || order.pickup == order.dropoff ||
            order.release < 0 || order.load < 0 || order.unload < 0) {
            throw std::runtime_error("Invalid or duplicate order");
        }
        input.orders.push_back(order);
    }
    std::sort(input.orders.begin(), input.orders.end(), [](const Order& a, const Order& b) {
        return std::tie(a.release, a.id) < std::tie(b.release, b.id);
    });

    std::set<int> seenVehicles;
    std::set<int> occupiedNodes;
    for (const auto& row : readTsv(directory / "vehicles.tsv", "vehicle\tnode", 2)) {
        Vehicle car{integer(row[0]), integer(row[1])};
        car.actualNode = car.node;
        if (car.id < 0 || !input.nodeExists(car.node) || !seenVehicles.insert(car.id).second ||
            !occupiedNodes.insert(car.node).second) {
            throw std::runtime_error("Invalid vehicle or occupied initial position");
        }
        input.vehicles.push_back(car);
    }
    if (input.vehicles.empty()) throw std::runtime_error("No vehicles supplied");
    std::sort(input.vehicles.begin(), input.vehicles.end(), [](const Vehicle& a, const Vehicle& b) {
        return a.id < b.id;
    });
    return input;
}

struct Move {
    int vehicle;
    int from;
    int to;
    int track;
    int order;
    bool loaded;
    double ready;
    double doorBegin;
    double begin;
    double end;
};

using ReservationUpdates = std::map<int, Bookings>;

struct Trip {
    pv::Path pickup;
    pv::Path delivery;
    ReservationUpdates nodes;
    ReservationUpdates tracks;
    std::vector<Move> moves;
    int terminal;
    double idleAt;
};

enum class Strategy { Baseline, Relocate };

Strategy strategy(std::string_view name) {
    if (name == "baseline") return Strategy::Baseline;
    if (name == "c") return Strategy::Relocate;
    throw std::invalid_argument("Expected baseline or c");
}

bool overlaps(double begin, double end, const pv::Booking& booking) {
    return begin + epsilon < booking.end && booking.begin + epsilon < end;
}

bool available(const std::vector<Bookings>& book, const ReservationUpdates& updates, int owner) {
    for (const auto& [resource, newBookings] : updates) {
        for (const auto& added : newBookings) {
            for (const auto& existing : book[resource]) {
                if (existing.owner != owner && overlaps(added.begin, added.end, existing)) return false;
            }
        }
    }
    return true;
}

std::ofstream output(const Directory& file) {
    std::ofstream stream(file);
    if (!stream) throw std::runtime_error("Cannot create output: " + file.string());
    stream.exceptions(std::ios::badbit | std::ios::failbit);
    stream << std::fixed << std::setprecision(9);
    return stream;
}

class Simulation {
public:
    Simulation(Input input, double weight, double horizon, Strategy strategy)
        : input_(std::move(input)),
          reservations_(static_cast<int>(input_.graph.adj.size()),
                        static_cast<int>(input_.equivalentTracks.size())),
          terminalOwner_(input_.graph.adj.size(), -1),
          traffic_{weight, congestionWindow},
          horizon_(horizon),
          blockedUntil_(horizon + stallLimit + 1.0),
          strategy_(strategy) {
        for (const auto& car : input_.vehicles) setHold(car.node, car.id, 0.0);
        for (const auto& order : input_.orders) {
            if (distanceToPickup_.count(order.pickup) == 0) {
                distanceToPickup_.emplace(order.pickup,
                    pv::routing_detail::distancesTo(input_.graph, order.pickup));
            }
        }
        if (strategy_ == Strategy::Relocate) {
            waitingNodes_ = safeWaitingNodes();
            std::vector<std::set<int>> neighbors(input_.graph.adj.size());
            for (const auto& [ends, edge] : input_.edges) {
                neighbors[ends.first].insert(ends.second);
                neighbors[ends.second].insert(ends.first);
            }
            for (int node : waitingNodes_) {
                if (neighbors[node].size() == 1) leafWaitingNodes_.insert(node);
            }
        }
    }

    void run() {
        if (input_.orders.empty()) return;
        const double lastRelease = input_.orders.back().release;
        while (true) {
            if (now_ >= horizon_) break;
            while (nextRelease_ < input_.orders.size() &&
                   input_.orders[nextRelease_].release <= now_) {
                input_.orders[nextRelease_].state = State::Pending;
                pending_.insert(nextRelease_++);
                lastProgress_ = now_;
            }
            completeReadyEvents();
            if (finished_ == input_.orders.size() && completions_.empty()) return;
            trimHistory();
            dispatch();

            double next = horizon_;
            if (nextRelease_ < input_.orders.size()) {
                next = std::min(next, input_.orders[nextRelease_].release);
            }
            if (!completions_.empty()) next = std::min(next, std::get<0>(completions_.top()));
            advance(next, lastRelease);
            if (stalled_) return;
        }

        // Arrival at the observation boundary is included in completed work.
        completeReadyEvents();
        while (nextRelease_ < input_.orders.size() &&
               input_.orders[nextRelease_].release <= now_) {
            input_.orders[nextRelease_++].state = State::Pending;
        }
    }

    void write(const Directory& directory, double wall) const {
        writeOrders(directory / "orders.csv");
        writeTraffic(directory);
        auto relocations = output(directory / "relocations.csv");
        relocations << "time_s,vehicle,from_node,to_node,arrived_s,distance_m,restored_order,event\n";
        for (const auto& [time, vehicle, from, to, arrival, distance, order, event] : relocations_) {
            relocations << time << ',' << vehicle << ',' << from << ',' << to << ',';
            writeObserved(relocations, arrival);
            relocations << distance << ',' << order << ',' << event << '\n';
        }
        auto engine = output(directory / "engine.json");
        engine << "{\n"
               << "  \"status\": \"" << (stalled_ ? "stalled" : "ok") << "\",\n"
               << "  \"observed_s\": " << now_ << ",\n"
               << "  \"wall_s\": " << wall << ",\n"
               << "  \"conflicts\": 0,\n"
               << "  \"stalls\": " << (stalled_ ? 1 : 0) << ",\n"
               << "  \"failed_orders\": 0,\n"
               << "  \"planning_attempts\": " << attempts_ << ",\n"
               << "  \"planning_failures\": " << failures_ << ",\n"
               << "  \"congestion_weight\": " << traffic_.weight << ",\n"
               << "  \"congestion_window_s\": " << traffic_.window << "\n"
               << "}\n";
    }

private:
    Input input_;
    pv::Reservations reservations_;
    std::vector<int> terminalOwner_;
    pv::TrafficPolicy traffic_;
    double horizon_;
    // pv::plan ends its safe-interval list with an unbounded interval. Giving it
    // an infinite reservation would yield [inf, inf] and permit fictitious moves.
    // Every accepted path ends before this sentinel, so idle holds still extend
    // beyond all simulated and committed movement.
    double blockedUntil_;
    Strategy strategy_;
    std::map<int, std::vector<double>> distanceToPickup_;
    std::set<std::size_t> pending_;
    std::vector<Move> moves_;
    std::vector<int> waitingNodes_;
    std::set<int> leafWaitingNodes_;
    std::vector<std::tuple<double, int, int, int, double, double, int, const char*>> relocations_;
    bool relocating_ = false;
    enum class Event { Unloaded, Parked };
    using Completion = std::tuple<double, std::size_t, Event>;
    std::priority_queue<Completion, std::vector<Completion>, std::greater<Completion>> completions_;
    using Motion = std::tuple<double, std::size_t, int, int>;
    std::priority_queue<Motion, std::vector<Motion>, std::greater<Motion>> motionEvents_;
    std::priority_queue<double, std::vector<double>, std::greater<double>> progress_;
    std::size_t nextRelease_ = 0;
    std::size_t finished_ = 0;
    std::size_t attempts_ = 0;
    std::size_t failures_ = 0;
    double now_ = 0;
    double lastProgress_ = 0;
    bool stalled_ = false;

    void completeReadyEvents() {
        while (!motionEvents_.empty() && std::get<0>(motionEvents_.top()) <= now_) {
            const auto [time, carIndex, expected, node] = motionEvents_.top();
            motionEvents_.pop();
            auto& car = input_.vehicles[carIndex];
            if (car.actualNode != expected) throw std::logic_error("Unexpected movement state");
            car.actualNode = node;
        }
        while (!completions_.empty() && std::get<0>(completions_.top()) <= now_) {
            const auto [time, carIndex, event] = completions_.top();
            completions_.pop();
            auto& car = input_.vehicles[carIndex];
            if (event == Event::Unloaded) {
                auto& order = input_.orders.at(static_cast<std::size_t>(car.order));
                if (car.actualNode != order.dropoff) {
                    throw std::logic_error("Unload completion does not match vehicle position");
                }
                order.state = State::Finished;
                car.order = -1;
                ++finished_;
            }
            if (event == Event::Parked) relocating_ = false;
            if (car.actualNode != car.node) throw std::logic_error("Unexpected dispatch position");
            car.busy = false;
            car.idleSince = time;
            lastProgress_ = now_;
        }
    }

    void setHold(int node, int owner, double begin) {
        reservations_.nodes[node].push_back({begin, blockedUntil_, owner});
        terminalOwner_[node] = owner;
    }

    void removeHold(pv::Reservations& reservations, std::vector<int>& terminalOwner,
                    const Vehicle& car, double time) const {
        auto& bookings = reservations.nodes[car.node];
        const auto hold = std::find_if(bookings.begin(), bookings.end(), [&](const pv::Booking& item) {
            return item.owner == car.id && item.end == blockedUntil_;
        });
        if (hold == bookings.end()) throw std::logic_error("Missing terminal hold");
        hold->end = time;
        terminalOwner[car.node] = -1;
    }

    void trimHistory() {
        const auto discard = [](Bookings& bookings, double threshold) {
            bookings.erase(std::remove_if(bookings.begin(), bookings.end(), [&](const pv::Booking& entry) {
                return entry.end <= threshold;
            }), bookings.end());
        };
        for (auto& bookings : reservations_.nodes) discard(bookings, now_);
        for (auto& bookings : reservations_.tracks) discard(bookings, now_ - traffic_.window / 2);
    }

    void advance(double next, double lastRelease) {
        while (!progress_.empty() && progress_.top() <= next) {
            const double progressTime = progress_.top();
            progress_.pop();
            const double stop = std::max(lastProgress_, lastRelease) + stallLimit;
            if (stop < progressTime) {
                now_ = stop;
                stalled_ = true;
                return;
            }
            lastProgress_ = std::max(lastProgress_, progressTime);
        }
        const double stop = std::max(lastProgress_, lastRelease) + stallLimit;
        now_ = std::min(next, stop);
        stalled_ = stop < next;
    }

    void appendPath(Trip& trip, const Vehicle& car, int order, const pv::Path& path,
                    bool loaded) const {
        for (std::size_t index = 0; index < path.size(); ++index) {
            const auto& leg = path[index];
            trip.nodes[leg.node].push_back({leg.arrival, leg.departure, car.id});
            if (index == 0) continue;
            const auto& prior = path[index - 1];
            const auto& edge = input_.edges.at({prior.node, leg.node});
            const double begin = prior.departure + edge.door;
            if (edge.door > 0) {
                trip.nodes[prior.node].push_back({prior.departure, begin, car.id});
            }
            const double ready = std::min(prior.departure,
                prior.arrival + pv::routing_detail::clearance);
            trip.moves.push_back({car.id, prior.node, leg.node, edge.track, order, loaded,
                                  ready, prior.departure, begin, leg.arrival});
            for (int resource : input_.equivalentTracks[edge.track]) {
                trip.tracks[resource].push_back({prior.departure, leg.arrival, car.id});
            }
        }
    }

    bool usable(const std::optional<pv::Path>& path) const {
        return path && !path->empty() && std::all_of(path->begin(), path->end(), [&](const pv::Leg& leg) {
            return std::isfinite(leg.arrival) && std::isfinite(leg.departure)
                && leg.arrival <= leg.departure && leg.departure < blockedUntil_;
        });
    }

    std::optional<Trip> planTrip(const Vehicle& car, const Order& order, double time,
                                const pv::Reservations& reservations,
                                const std::vector<int>& terminalOwner) const {
        const auto unavailable = [&](int node) {
            return terminalOwner[node] >= 0 && terminalOwner[node] != car.id;
        };
        if (unavailable(order.dropoff)) return std::nullopt;
        auto pickup = pv::plan(input_.graph, reservations, car.node, order.pickup, time, time,
                               order.load, true, car.id, traffic_);
        if (!usable(pickup)) return std::nullopt;
        double ready = pickup->back().departure;
        // The last booking becomes a real idle hold after the unload. Pick a safe
        // interval that also permits this hold, including earlier committed trips.
        for (const auto& booking : reservations.nodes[order.dropoff]) {
            if (booking.owner != car.id) ready = std::max(ready, booking.end);
        }
        auto delivery = pv::plan(input_.graph, reservations, order.pickup, order.dropoff,
                                 pickup->back().departure, ready, order.unload, true,
                                 car.id, traffic_);
        if (!usable(delivery)) return std::nullopt;
        const double unloadFinish = delivery->back().departure;
        Trip trip{std::move(*pickup), std::move(*delivery), {}, {}, {}, order.dropoff, unloadFinish};
        appendPath(trip, car, order.id, trip.pickup, false);
        appendPath(trip, car, order.id, trip.delivery, true);
        trip.nodes[trip.terminal].push_back({trip.idleAt, blockedUntil_, car.id});
        // The door opens at the origin node after usual graph readiness. Check
        // that extra node interval before committing either leg of the order.
        if (!canCommit(reservations, trip, car.id)) return std::nullopt;
        return trip;
    }

    bool canCommit(const pv::Reservations& reservations, const Trip& trip, int owner) const {
        return available(reservations.nodes, trip.nodes, owner)
            && available(reservations.tracks, trip.tracks, owner);
    }

    void applyBookings(pv::Reservations& reservations, std::vector<int>& terminalOwner,
                       const Vehicle& car, const Trip& trip) const {
        if (car.actualNode != car.node) throw std::logic_error("Vehicle not at dispatch position");
        removeHold(reservations, terminalOwner, car, now_);
        for (const auto& [node, bookings] : trip.nodes) {
            reservations.nodes[node].insert(reservations.nodes[node].end(), bookings.begin(), bookings.end());
        }
        for (const auto& [track, bookings] : trip.tracks) {
            reservations.tracks[track].insert(reservations.tracks[track].end(), bookings.begin(), bookings.end());
        }
        terminalOwner[trip.terminal] = car.id;
    }

    void recordMoves(std::size_t carIndex, const Trip& trip) {
        for (const auto& move : trip.moves) {
            moves_.push_back(move);
            motionEvents_.emplace(move.begin, carIndex, move.from, -1);
            motionEvents_.emplace(move.end, carIndex, -1, move.to);
            progress_.push(move.begin);
            progress_.push(move.end);
        }
        lastProgress_ = now_;
    }

    void commit(std::size_t carIndex, std::size_t orderIndex, const Trip& trip) {
        auto& car = input_.vehicles[carIndex];
        auto& order = input_.orders[orderIndex];
        applyBookings(reservations_, terminalOwner_, car, trip);
        order.assigned = now_;
        order.picked = trip.pickup.back().arrival + order.load;
        order.dropped = trip.delivery.back().arrival;
        order.finished = trip.delivery.back().departure;
        order.vehicle = car.id;
        order.state = State::Active;
        car.node = trip.terminal;
        car.order = static_cast<int>(orderIndex);
        car.busy = true;
        completions_.push({order.finished, carIndex, Event::Unloaded});
        progress_.push(order.picked);
        progress_.push(order.finished);
        recordMoves(carIndex, trip);
    }

    std::vector<bool> reachable(int start, const std::set<int>& excluded) const {
        std::vector<bool> visited(input_.graph.adj.size());
        if (excluded.count(start)) return visited;
        std::vector<int> stack{start};
        visited[start] = true;
        while (!stack.empty()) {
            const int node = stack.back();
            stack.pop_back();
            for (const auto& edge : input_.graph.adj[node]) {
                if (!visited[edge.to] && !excluded.count(edge.to)) {
                    visited[edge.to] = true;
                    stack.push_back(edge.to);
                }
            }
        }
        return visited;
    }

    std::set<int> serviceNodes() const {
        std::set<int> result;
        for (const auto& order : input_.orders) {
            result.insert(order.pickup);
            result.insert(order.dropoff);
        }
        return result;
    }

    bool preservesServiceConnectivity(int candidate, std::set<int> parked,
                                      const std::set<int>& services) const {
        bool canEnter = false;
        bool canExit = false;
        const auto fromCandidate = reachable(candidate, parked);
        auto withCandidate = parked;
        withCandidate.insert(candidate);
        for (int origin : services) {
            const auto before = reachable(origin, parked);
            const auto after = reachable(origin, withCandidate);
            canEnter = canEnter || before[candidate];
            canExit = canExit || fromCandidate[origin];
            for (int destination : services) {
                if (before[destination] && !after[destination]) return false;
            }
        }
        return canEnter && canExit;
    }

    std::vector<int> safeWaitingNodes() const {
        const auto services = serviceNodes();
        std::vector<int> result;
        for (int candidate : input_.waitingNodes) {
            if (!services.count(candidate) && preservesServiceConnectivity(candidate, {}, services)) {
                result.push_back(candidate);
            }
        }
        return result;
    }

    struct Relocation {
        std::size_t carIndex;
        Trip trip;
        double distance;
        int restoredOrder;
    };

    int recoveredOrder(const std::vector<std::size_t>& idle, std::size_t moved,
                       const Trip& trip, const std::vector<std::size_t>& recoverable) const {
        // Try the pending orders at the same future clock time in both states.
        // This rules out accepting a move solely because an unrelated booking expires.
        auto trialReservations = reservations_;
        auto trialOwners = terminalOwner_;
        applyBookings(trialReservations, trialOwners, input_.vehicles[moved], trip);
        std::set<std::pair<int, int>> seen;
        for (std::size_t orderIndex : recoverable) {
            const auto& order = input_.orders[orderIndex];
            if (!seen.emplace(order.pickup, order.dropoff).second) continue;
            bool previouslyFeasible = false;
            bool newlyFeasible = false;
            for (std::size_t carIndex : idle) {
                auto car = input_.vehicles[carIndex];
                if (planTrip(car, order, trip.idleAt, reservations_, terminalOwner_)) {
                    previouslyFeasible = true;
                    break;
                }
                if (carIndex == moved) car.node = trip.terminal;
                if (planTrip(car, order, trip.idleAt, trialReservations, trialOwners)) {
                    newlyFeasible = true;
                }
            }
            if (newlyFeasible && !previouslyFeasible) return order.id;
        }
        return -1;
    }

    void tryRelocate(const std::vector<std::size_t>& idle) {
        const auto services = serviceNodes();
        std::set<int> parked;
        for (int node : waitingNodes_) {
            // A leaf waiting site is never interior to a directed route between
            // distinct remaining nodes. Its occupancy cannot affect the test.
            if (terminalOwner_[node] >= 0 && !leafWaitingNodes_.count(node)) {
                parked.insert(node);
            }
        }
        std::set<int> idleOwners;
        for (std::size_t index : idle) idleOwners.insert(input_.vehicles[index].id);
        std::vector<std::size_t> recoverable;
        for (std::size_t index : pending_) {
            const int owner = terminalOwner_[input_.orders[index].dropoff];
            // Moving one idle owner does not change any active vehicle's terminal hold.
            if (owner < 0 || idleOwners.count(owner)) recoverable.push_back(index);
        }
        std::map<std::set<int>, std::map<int, bool>> topology;
        std::optional<Relocation> best;
        bool couldMove = false;
        const auto rank = [&](const Relocation& option) {
            return std::make_tuple(option.distance, input_.vehicles[option.carIndex].id,
                                   option.trip.terminal);
        };
        for (std::size_t carIndex : idle) {
            const auto& car = input_.vehicles[carIndex];
            auto otherParked = parked;
            otherParked.erase(car.node);
            auto& reachableDestinations = topology[otherParked];
            for (int destination : waitingNodes_) {
                if (destination == car.node || terminalOwner_[destination] >= 0) continue;
                auto [eligible, fresh] = reachableDestinations.emplace(destination, false);
                if (fresh) {
                    eligible->second = otherParked.empty()
                        || preservesServiceConnectivity(destination, otherParked, services);
                }
                if (!eligible->second) continue;
                double ready = now_;
                for (const auto& booking : reservations_.nodes[destination]) {
                    if (booking.owner != car.id) ready = std::max(ready, booking.end);
                }
                auto path = pv::plan(input_.graph, reservations_, car.node, destination,
                                     now_, ready, 0.0, true, car.id, traffic_);
                if (!usable(path) || path->back().arrival >= horizon_) continue;
                Relocation option{carIndex, Trip{{}, {}, {}, {}, {}, destination,
                                  path->back().arrival}, 0.0, -1};
                appendPath(option.trip, car, -1, *path, false);
                option.trip.nodes[destination].push_back({option.trip.idleAt, blockedUntil_, car.id});
                if (!canCommit(reservations_, option.trip, car.id)) continue;
                couldMove = true;
                if (recoverable.empty()) break;
                for (const auto& move : option.trip.moves) {
                    option.distance += input_.edges.at({move.from, move.to}).length;
                }
                if (best && rank(*best) <= rank(option)) continue;
                option.restoredOrder = recoveredOrder(idle, carIndex, option.trip, recoverable);
                if (option.restoredOrder >= 0) best = std::move(option);
            }
            if (recoverable.empty() && couldMove) break;
        }
        if (!best) {
            const auto reason = waitingNodes_.empty() ? "no_safe_waiting_node"
                : couldMove ? "no_recovering_relocation" : "no_feasible_waiting_route";
            for (std::size_t index : idle) {
                const auto& car = input_.vehicles[index];
                relocations_.emplace_back(now_, car.id, car.node, -1, -1, 0.0, -1, reason);
            }
            return;
        }
        auto& car = input_.vehicles[best->carIndex];
        const auto& trip = best->trip;
        relocations_.emplace_back(now_, car.id, car.node, trip.terminal, trip.idleAt,
                                  best->distance, best->restoredOrder, "committed");
        applyBookings(reservations_, terminalOwner_, car, trip);
        car.node = trip.terminal;
        car.busy = true;
        relocating_ = true;
        completions_.push({trip.idleAt, best->carIndex, Event::Parked});
        recordMoves(best->carIndex, trip);
    }

    void dispatch() {
        std::vector<std::size_t> idle;
        for (std::size_t index = 0; index < input_.vehicles.size(); ++index) {
            if (!input_.vehicles[index].busy) idle.push_back(index);
        }
        std::set<std::pair<int, int>> unable;
        bool submitted = false;
        auto next = pending_.begin();
        while (next != pending_.end() && !idle.empty()) {
            const std::size_t orderIndex = *next;
            const auto& order = input_.orders[orderIndex];
            const auto stations = std::make_pair(order.pickup, order.dropoff);
            if (unable.count(stations)) {
                ++next;
                continue;
            }
            const auto& distances = distanceToPickup_.at(order.pickup);
            const auto rank = [&](std::size_t index) {
                const auto& car = input_.vehicles[index];
                return std::make_tuple(distances[car.node], car.idleSince, car.id);
            };
            std::sort(idle.begin(), idle.end(), [&](std::size_t a, std::size_t b) {
                return rank(a) < rank(b);
            });
            auto car = idle.begin();
            for (; car != idle.end(); ++car) {
                ++attempts_;
                auto trip = planTrip(input_.vehicles[*car], order, now_, reservations_, terminalOwner_);
                if (trip) {
                    commit(*car, orderIndex, *trip);
                    break;
                }
                ++failures_;
            }
            if (car == idle.end()) {
                unable.insert(stations);
                ++next;
            } else {
                submitted = true;
                idle.erase(car);
                pending_.erase(next);
                // A new route may release a station that was blocking an older job.
                next = pending_.begin();
                unable.clear();
            }
        }
        if (!submitted && strategy_ == Strategy::Relocate && !relocating_
            && !pending_.empty() && !idle.empty()) {
            tryRelocate(idle);
        }
    }

    void writeObserved(std::ostream& stream, double time) const {
        if (time >= 0 && time <= now_) stream << time;
        stream << ',';
    }

    void writeOrders(const Directory& file) const {
        auto stream = output(file);
        stream << "order,release_s,assigned_s,pickup_s,dropoff_s,finished_s,vehicle,state\n";
        for (const auto& order : input_.orders) {
            stream << order.id << ',' << order.release << ',';
            writeObserved(stream, order.assigned);
            writeObserved(stream, order.picked);
            writeObserved(stream, order.dropped);
            writeObserved(stream, order.finished);
            if (order.vehicle >= 0) stream << order.vehicle;
            const char* state = "unreleased";
            switch (order.state) {
                case State::Unreleased: break;
                case State::Pending: state = "pending"; break;
                case State::Active: state = "active"; break;
                case State::Finished: state = "finished"; break;
            }
            stream << ',' << state << '\n';
        }
    }

    void writeTraffic(const Directory& directory) const {
        auto tracks = output(directory / "tracks.csv");
        auto waits = output(directory / "approach_waits.csv");
        auto door = output(directory / "door.csv");
        tracks << "vehicle,track,from_node,to_node,begin_s,end_s,wait_s,loaded,order\n";
        waits << "vehicle,track,from_node,to_node,begin_s,end_s,order\n";
        door << "vehicle,track,begin_s,end_s,order\n";
        auto moves = moves_;
        std::sort(moves.begin(), moves.end(), [](const Move& a, const Move& b) {
            return std::tie(a.begin, a.vehicle, a.track) < std::tie(b.begin, b.vehicle, b.track);
        });
        for (const auto& move : moves) {
            const double waited = move.doorBegin - move.ready;
            if (waited > epsilon && move.ready < now_) {
                waits << move.vehicle << ',' << move.track << ',' << move.from << ',' << move.to
                      << ',' << move.ready << ',' << std::min(move.doorBegin, now_) << ','
                      << move.order << '\n';
            }
            if (move.begin > move.doorBegin + epsilon && move.doorBegin < now_) {
                door << move.vehicle << ',' << move.track << ',' << move.doorBegin << ','
                     << std::min(move.begin, now_) << ',' << move.order << '\n';
            }
            if (move.begin >= now_) continue;
            tracks << move.vehicle << ',' << move.track << ',' << move.from << ',' << move.to
                   << ',' << move.begin << ',';
            writeObserved(tracks, move.end);
            tracks << std::max(0.0, waited) << ',' << move.loaded << ',' << move.order << '\n';
        }
    }
};

}  // namespace

int main(int argc, char** argv) {
    if (argc != 5 && argc != 6) {
        std::cerr << "usage: pv_benchmark INPUT_DIR OUTPUT_DIR WEIGHT HORIZON [baseline|c]\n";
        return 2;
    }
    try {
        const auto started = std::chrono::steady_clock::now();
        const double weight = number(argv[3]);
        const double horizon = number(argv[4]);
        if (weight < 0 || horizon <= 0) throw std::invalid_argument("Invalid weight or horizon");
        Simulation simulation(load(Directory(argv[1])), weight, horizon,
                              argc == 6 ? strategy(argv[5]) : Strategy::Baseline);
        simulation.run();
        const double wall = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
        simulation.write(Directory(argv[2]), wall);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
