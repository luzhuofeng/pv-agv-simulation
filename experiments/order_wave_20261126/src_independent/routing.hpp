#pragma once

#include <algorithm>
#include <cmath>
#include <functional>
#include <limits>
#include <map>
#include <optional>
#include <queue>
#include <tuple>
#include <utility>
#include <vector>

namespace pv {

struct Edge {
    int to;
    double seconds;
    int track;
};

struct Graph {
    std::vector<std::vector<Edge>> adj;
    std::vector<std::pair<double, double>> xy;
};

struct Leg {
    int node;
    double arrival;
    double departure;
    int incomingTrack = -1;
    double turnSeconds = 0;
};

using Path = std::vector<Leg>;

struct Booking {
    double begin;
    double end;
    // Owner identifies the vehicle that committed the reservation. It is used
    // only for diagnosis (wait-for relations), never for planning decisions.
    int owner = -1;
};

struct Reservations {
    std::vector<std::vector<Booking>> nodes;
    std::vector<std::vector<Booking>> tracks;

    Reservations(int nodeCount, int trackCount)
        : nodes(nodeCount), tracks(trackCount) {}

    void add(const Path& path, int owner = -1) {
        for (std::size_t i = 0; i < path.size(); ++i) {
            const auto& leg = path[i];
            nodes.at(leg.node).push_back({leg.arrival, leg.departure, owner});
            if (i > 0) {
                tracks.at(leg.incomingTrack).push_back(
                    {path[i - 1].departure, leg.arrival, owner});
            }
        }
    }

    // Give back the future reservations of one owner. Used only when a vehicle
    // that has just unloaded is re-dispatched from the delivery berth: the
    // released intervals belong exclusively to that vehicle, so no other plan
    // can become infeasible.
    void release(int owner, double fromTime) {
        auto drop = [&](std::vector<Booking>& list) {
            list.erase(std::remove_if(list.begin(), list.end(), [&](const Booking& booking) {
                return booking.owner == owner && booking.begin >= fromTime;
            }), list.end());
        };
        for (auto& list : nodes) drop(list);
        for (auto& list : tracks) drop(list);
    }

    // Exact inverse of release for one path: re-adds only the intervals whose
    // begin lies at or after fromTime (release removed begin >= fromTime).
    void addSuffix(const Path& path, int owner, double fromTime) {
        for (std::size_t i = 0; i < path.size(); ++i) {
            const auto& leg = path[i];
            if (leg.arrival >= fromTime) {
                nodes.at(leg.node).push_back({leg.arrival, leg.departure, owner});
            }
            if (i > 0 && path[i - 1].departure >= fromTime) {
                tracks.at(leg.incomingTrack).push_back(
                    {path[i - 1].departure, leg.arrival, owner});
            }
        }
    }
};

namespace routing_detail {

constexpr double clearance = 0.1;
constexpr double infinity = std::numeric_limits<double>::infinity();
constexpr double pi = 3.14159265358979323846;

inline std::optional<double> heading(const Graph& graph, int from, int to) {
    if (from < 0) return std::nullopt;
    const auto [x, y] = graph.xy[from];
    const auto [nextX, nextY] = graph.xy[to];
    if (nextX == x && nextY == y) return std::nullopt;
    return std::atan2(nextY - y, nextX - x);
}

inline double angleBetween(std::optional<double> from, std::optional<double> to) {
    return from && to ? std::abs(std::remainder(*to - *from, 2 * pi)) : 0;
}

inline std::vector<Booking> merged(std::vector<Booking> bookings) {
    std::sort(bookings.begin(), bookings.end(), [](const Booking& a, const Booking& b) {
        return a.begin < b.begin;
    });
    std::vector<Booking> result;
    for (const auto& booking : bookings) {
        if (booking.end <= booking.begin) continue;
        if (!result.empty() && booking.begin <= result.back().end) {
            result.back().end = std::max(result.back().end, booking.end);
        } else {
            result.push_back(booking);
        }
    }
    return result;
}

inline std::vector<double> distancesTo(const Graph& graph, int goal, double edgeClearance = 0.0) {
    const int count = static_cast<int>(graph.adj.size());
    std::vector<std::vector<std::pair<int, double>>> reverse(count);
    for (int from = 0; from < count; ++from) {
        for (const auto& edge : graph.adj[from]) {
            if (edge.to >= 0 && edge.to < count && edge.seconds >= 0 &&
                std::isfinite(edge.seconds)) {
                reverse[edge.to].push_back({from, edge.seconds + edgeClearance});
            }
        }
    }
    std::vector<double> distances(count, infinity);
    using Item = std::pair<double, int>;
    std::priority_queue<Item, std::vector<Item>, std::greater<Item>> queue;
    distances[goal] = 0;
    queue.push({0, goal});
    while (!queue.empty()) {
        const auto [distance, node] = queue.top();
        queue.pop();
        if (distance != distances[node]) continue;
        for (const auto& [previous, weight] : reverse[node]) {
            const double next = distance + weight;
            if (next < distances[previous]) {
                distances[previous] = next;
                queue.push({next, previous});
            }
        }
    }
    return distances;
}

}  // namespace routing_detail

inline double distance(const Graph& graph, int start, int goal) {
    const int count = static_cast<int>(graph.adj.size());
    if (start < 0 || goal < 0 || start >= count || goal >= count) {
        return routing_detail::infinity;
    }
    return routing_detail::distancesTo(graph, goal)[start];
}

struct TrafficPolicy {
    double weight = 0.0;
    double window = 30.0;
    int entryTrack = -1;
    double entryHeadway = 0.0;
};

struct TurnPolicy {
    double secondsPerRadian = 0;
    bool heuristic = false;
};

struct SearchStats {
    std::size_t expanded = 0;
};

inline double reservedFraction(const std::vector<Booking>& bookings, double begin, double end) {
    const auto first = std::lower_bound(bookings.begin(), bookings.end(), begin,
        [](const Booking& booking, double time) { return booking.end <= time; });
    double busy = 0.0;
    for (auto it = first; it != bookings.end() && it->begin < end; ++it) {
        busy += std::min(end, it->end) - std::max(begin, it->begin);
    }
    return std::clamp(busy / (end - begin), 0.0, 1.0);
}

inline std::optional<Path> plan(const Graph& graph, const Reservations& reservations,
                                int start, int goal, double now, double ready,
                                double service, bool enhanced, int ignoreOwner = -1,
                                const TrafficPolicy& traffic = {},
                                double earliestEntry = 0.0, const TurnPolicy& turns = {},
                                int initialPrevious = -1, SearchStats* stats = nullptr) {
    using namespace routing_detail;
    const int count = static_cast<int>(graph.adj.size());
    const bool physicalTurns = turns.secondsPerRadian > 0;
    if (start < 0 || goal < 0 || start >= count || goal >= count ||
        reservations.nodes.size() != graph.adj.size() || !std::isfinite(now) ||
        !std::isfinite(ready) || !std::isfinite(service) || now < 0 || service < 0 ||
        (physicalTurns && (!enhanced || graph.xy.size() != graph.adj.size() ||
                           initialPrevious < -1 || initialPrevious >= count))) {
        return std::nullopt;
    }

    std::vector<std::vector<Booking>> safe(count);
    for (int node = 0; node < count; ++node) {
        double begin = now;
        std::vector<Booking> future;
        for (const auto& booking : reservations.nodes[node]) {
            if (booking.end > now && booking.owner != ignoreOwner) future.push_back(booking);
        }
        for (const auto& occupied : merged(std::move(future))) {
            if (occupied.begin > begin) safe[node].push_back({begin, occupied.begin});
            begin = std::max(begin, occupied.end);
        }
        safe[node].push_back({begin, infinity});
    }
    std::vector<std::vector<Booking>> occupiedTracks;
    occupiedTracks.reserve(reservations.tracks.size());
    for (std::size_t trackId = 0; trackId < reservations.tracks.size(); ++trackId) {
        const auto& track = reservations.tracks[trackId];
        const bool metered = int(trackId) == traffic.entryTrack;
        std::vector<Booking> future;
        for (const auto& booking : track) {
            if ((booking.end > now || (traffic.weight > 0 && booking.end > now - traffic.window / 2)
                 || (metered && booking.begin + traffic.entryHeadway > now))
                && booking.owner != ignoreOwner) future.push_back(booking);
        }
        if (metered) {
            // Preserve individual entrance times for the headway constraint.
            std::sort(future.begin(), future.end(),
                [](const Booking& a, const Booking& b) { return a.begin < b.begin; });
            occupiedTracks.push_back(std::move(future));
        } else {
            occupiedTracks.push_back(merged(std::move(future)));
        }
    }

    struct Record {
        int node;
        int interval;
        double arrival;
        int parentRecord;
        int track;
        double parentDeparture;
        double preference;
        double parentTurnSeconds;
    };
    std::vector<Record> records;
    // In enhanced mode the previous node distinguishes incoming headings.
    using State = std::tuple<int, int, int>;
    std::map<State, int> best;
    struct QueueItem {
        double priority;
        double arrival;
        int record;
        bool operator>(const QueueItem& other) const {
            if (priority != other.priority) return priority > other.priority;
            return arrival > other.arrival;
        }
    };
    const auto heuristic = enhanced ? distancesTo(graph, goal) : std::vector<double>(count, 0);
    std::vector<std::optional<double>> goalHeadings;
    if (physicalTurns && turns.heuristic) {
        for (int from = 0; from < count; ++from) {
            for (const auto& edge : graph.adj[from]) {
                if (edge.to == goal) goalHeadings.push_back(heading(graph, from, goal));
            }
        }
    }
    const auto estimate = [&](int node, int previous) {
        if (goalHeadings.empty() || node == goal) return heuristic[node];
        const auto bearing = heading(graph, node, goal);
        double entryTurn = infinity;
        for (const auto incoming : goalHeadings) {
            entryTurn = std::min(entryTurn, angleBetween(bearing, incoming));
        }
        return heuristic[node] + turns.secondsPerRadian *
            (angleBetween(heading(graph, previous, node), bearing) + entryTurn);
    };
    const int startPrevious = physicalTurns ? initialPrevious : -1;
    std::priority_queue<QueueItem, std::vector<QueueItem>, std::greater<QueueItem>> queue;
    for (int i = 0; i < static_cast<int>(safe[start].size()); ++i) {
        if (now >= safe[start][i].begin && now + clearance <= safe[start][i].end) {
            records.push_back({start, i, now, -1, -1, 0, 0, 0});
            best[{start, i, startPrevious}] = 0;
            queue.push({now + estimate(start, startPrevious), now, 0});
            break;
        }
    }
    while (!queue.empty()) {
        const auto current = queue.top();
        queue.pop();
        // Records are never modified; descendants retain their exact predecessor.
        const Record currentRecord = records[current.record];
        const int previousNode = currentRecord.parentRecord < 0
            ? startPrevious : records[currentRecord.parentRecord].node;
        const State state{currentRecord.node, currentRecord.interval,
                          enhanced ? previousNode : -1};
        if (best.at(state) != current.record) continue;
        const auto currentSafe = safe[currentRecord.node][currentRecord.interval];
        const double goalDeparture = std::max(currentRecord.arrival + clearance,
                                               std::max(currentRecord.arrival, ready) + service);
        if (currentRecord.node == goal && goalDeparture <= currentSafe.end) {
            Path result;
            int record = current.record;
            double departure = goalDeparture;
            double turnSeconds = 0;
            while (record >= 0) {
                const auto& entry = records[record];
                result.push_back({entry.node, entry.arrival, departure, entry.track, turnSeconds});
                departure = entry.parentDeparture;
                turnSeconds = entry.parentTurnSeconds;
                record = entry.parentRecord;
            }
            std::reverse(result.begin(), result.end());
            return result;
        }
        if (stats) ++stats->expanded;
        const auto incomingHeading = physicalTurns
            ? heading(graph, previousNode, currentRecord.node) : std::nullopt;
        for (const auto& edge : graph.adj[currentRecord.node]) {
            if (edge.to < 0 || edge.to >= count || edge.track < 0 ||
                edge.track >= static_cast<int>(occupiedTracks.size()) ||
                !std::isfinite(edge.seconds) || edge.seconds <= 0) continue;
            const double turnSeconds = physicalTurns ? turns.secondsPerRadian *
                angleBetween(incomingHeading, heading(graph, currentRecord.node, edge.to)) : 0;
            const double readyToDepart = currentRecord.arrival + clearance + turnSeconds;
            for (int nextInterval = 0; nextInterval < static_cast<int>(safe[edge.to].size());
                 ++nextInterval) {
                const auto nextSafe = safe[edge.to][nextInterval];
                double departure = std::max(readyToDepart, nextSafe.begin - edge.seconds);
                const auto& track = occupiedTracks[edge.track];
                const bool metered = edge.track == traffic.entryTrack;
                if (metered) departure = std::max(departure, earliestEntry);
                auto first = std::lower_bound(track.begin(), track.end(), departure,
                    [](const Booking& booking, double time) { return booking.end <= time; });
                if (metered) {
                    first = std::lower_bound(track.begin(), track.end(), departure,
                        [&](const Booking& booking, double time) {
                            return std::max(booking.end, booking.begin + traffic.entryHeadway) <= time;
                        });
                }
                for (auto it = first; it != track.end(); ++it) {
                    const auto& occupied = *it;
                    if (metered) {
                        if (departure + std::max(edge.seconds, traffic.entryHeadway) <= occupied.begin) break;
                        departure = std::max(departure,
                            std::max(occupied.end, occupied.begin + traffic.entryHeadway));
                        continue;
                    }
                    if (departure + edge.seconds <= occupied.begin) break;
                    if (departure < occupied.end && departure + edge.seconds > occupied.begin) {
                        departure = occupied.end;
                    }
                }
                const double arrival = departure + edge.seconds;
                if (departure > currentSafe.end || arrival < nextSafe.begin ||
                    arrival + clearance > nextSafe.end) continue;
                double preference = currentRecord.preference;
                if (enhanced) {
                    // These are search preferences, not simulated travel time.
                    preference += 0.05 * (physicalTurns ? departure - readyToDepart
                        : departure - currentRecord.arrival - clearance);
                    if (graph.xy.size() == graph.adj.size()) {
                        const auto [x, y] = graph.xy[currentRecord.node];
                        const auto [nextX, nextY] = graph.xy[edge.to];
                        const auto [goalX, goalY] = graph.xy[goal];
                        if (std::hypot(nextX - goalX, nextY - goalY) >
                            std::hypot(x - goalX, y - goalY)) {
                            preference += 0.2;
                        }
                        if (!physicalTurns && previousNode >= 0) {
                            const auto [previousX, previousY] = graph.xy[previousNode];
                            const double ax = x - previousX;
                            const double ay = y - previousY;
                            const double bx = nextX - x;
                            const double by = nextY - y;
                            const double scale = std::hypot(ax, ay) * std::hypot(bx, by);
                            if (scale > 0) {
                                const double cosine = std::clamp((ax * bx + ay * by) / scale,
                                                                 -1.0, 1.0);
                                preference += 0.4 * (1.0 - cosine);
                            }
                        }
                    }
                }
                if (traffic.weight > 0) {
                    const double center = (departure + arrival) / 2;
                    const double half = traffic.window / 2;
                    preference += traffic.weight * edge.seconds
                        * reservedFraction(track, center - half, center + half);
                }
                const State nextState{edge.to, nextInterval,
                                      enhanced ? currentRecord.node : -1};
                auto existing = best.find(nextState);
                if (existing == best.end() || arrival < records[existing->second].arrival) {
                    const int record = static_cast<int>(records.size());
                    records.push_back({edge.to, nextInterval, arrival, current.record,
                                       edge.track, departure, preference, turnSeconds});
                    best[nextState] = record;
                    queue.push({arrival + estimate(edge.to, currentRecord.node) + preference,
                                arrival, record});
                }
            }
        }
    }
    return std::nullopt;
}

}  // namespace pv
