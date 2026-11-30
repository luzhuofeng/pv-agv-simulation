#pragma once

#include "battery.hpp"
#include "dqn_agent.hpp"
#include "dqn_grid.hpp"

namespace pv {

enum class RoutePhase { Pickup, Delivery, Return };

class DqnRouter {
public:
    DqnRouter(const Graph& graph, const BatteryModel& battery, unsigned seed, bool improved,
              bool training, double trafficWeight = 0.0)
        : grid_(graph), battery_(battery), agent_(seed, improved), training_(training),
          trafficWeight_(trafficWeight) {}

    void load(const std::string& file) { agent_.load(file); }
    void save(const std::string& file) const { agent_.save(file); }
    std::size_t calls() const { return calls_; }
    std::size_t failures() const { return failures_; }
    std::size_t updates() const { return agent_.updates(); }
    std::size_t samples() const { return agent_.samples(); }
    double loss() const { return agent_.loss(); }
    std::size_t budgetFailures() const { return budgetFailures_; }

    std::optional<Path> plan(const Graph& graph, const GridMap& grid,
                             const Reservations& reservations, int start, int goal,
                             double now, double ready, double service, RoutePhase phase,
                             double usableWh, int ignoreOwner = -1) {
        ++calls_;
        auto path = rollout(graph, grid, reservations, start, goal, now, ready, service,
                            phase, usableWh, ignoreOwner);
        if (!path) ++failures_;
        return path;
    }

private:
    static constexpr double clearance = routing_detail::clearance;
    static constexpr double waitStep = 1.0;
    using QRow = std::array<double, gridActionCount>;

    struct Position { int node; std::size_t window; double time; };
    struct Move { Position position; double departure; int track; };
    using Moves = std::array<std::optional<Move>, gridActionCount>;
    using Windows = std::vector<std::vector<Booking>>;

    struct Observation {
        DqnAgent::Features features{};
        DqnAgent::Mask legal{};
        Moves moves{};
    };

    struct Label { double time, moving; };

    struct Search {
        const Graph& graph;
        const GridMap& grid;
        const Windows& safe;
        const Windows& tracks;
        const std::vector<double>& distance;
        const std::vector<double>& withClearance;
        int goal;
        double start, ready, service, limit, movingLimit;
        RoutePhase phase;
        std::vector<std::vector<std::vector<Label>>> labels;
        std::size_t remaining;
    };

    GridMap grid_;
    const BatteryModel& battery_;
    DqnAgent agent_;
    bool training_;
    double trafficWeight_;
    std::map<int, std::vector<QRow>> expert_;
    std::size_t calls_ = 0, failures_ = 0, budgetFailures_ = 0;

    static Windows future(const Windows& resources, double now, int owner) {
        Windows result(resources.size());
        for (std::size_t i = 0; i < resources.size(); ++i) {
            for (const auto& booking : resources[i]) {
                if (booking.end > now && (owner < 0 || owner != booking.owner)) {
                    result[i].push_back(booking);
                }
            }
            result[i] = routing_detail::merged(std::move(result[i]));
        }
        return result;
    }

    static Windows freeWindows(const Windows& nodes, double now, int owner) {
        auto occupied = future(nodes, now, owner);
        Windows safe(nodes.size());
        for (std::size_t i = 0; i < nodes.size(); ++i) {
            double begin = now;
            for (const auto& block : occupied[i]) {
                if (block.begin > begin) safe[i].push_back({begin, block.begin});
                begin = std::max(begin, block.end);
            }
            safe[i].push_back({begin, never});
        }
        return safe;
    }

    static double finishAt(double arrival, double ready, double service) {
        return std::max(arrival + clearance, std::max(arrival, ready) + service);
    }

    static std::optional<Move> firstMove(const Position& position, const Edge& edge,
                                         const Windows& safe, const Windows& tracks,
                                         int goal, double ready, double service, double limit,
                                         std::size_t firstWindow = 0) {
        const double lastDeparture = safe[position.node][position.window].end;
        for (std::size_t i = firstWindow; i < safe[edge.to].size(); ++i) {
            const auto& window = safe[edge.to][i];
            double departure = std::max(position.time + clearance, window.begin - edge.seconds);
            if (departure + edge.seconds < window.begin) departure = std::nextafter(departure, never);
            for (const auto& block : tracks.at(edge.track)) {
                if (block.end <= departure) continue;
                if (departure + edge.seconds <= block.begin) break;
                departure = block.end;
            }
            if (departure > lastDeparture) break;
            const double arrival = departure + edge.seconds;
            const double end = edge.to == goal ? finishAt(arrival, ready, service) : arrival + clearance;
            if (arrival >= window.begin && end <= window.end && end <= limit) {
                return Move{{edge.to, i, arrival}, departure, edge.track};
            }
        }
        return std::nullopt;
    }

    static double scaled(double value, double divisor) {
        return std::clamp(value / divisor, -1.0, 1.0);
    }

    Observation observe(const Graph& graph, const GridMap& grid, const Position& position,
                        const Windows& safe, const Windows& tracks, const std::vector<double>& distance,
                        int goal, double start, double ready, double service, double limit,
                        RoutePhase phase, double usableWh) const {
        Observation result;
        const auto [x, y] = graph.xy[position.node];
        const auto [gx, gy] = graph.xy[goal];
        result.features[0] = scaled(gx - x, 35);
        result.features[1] = scaled(gy - y, 35);
        result.features[2] = scaled(distance[position.node], 60);
        result.features[3] = scaled(position.time - start, 120);
        result.features[4] = scaled(std::max(0.0, ready - position.time), 60);
        result.features[5] = battery_.enabled() ? scaled(usableWh, battery_.capacityWh) : 1.0;
        result.features[6] = static_cast<int>(phase) / 2.0;
        for (int a = 0; a < gridWait; ++a) {
            const auto& edge = grid.moves(position.node)[a];
            if (!edge || !std::isfinite(distance[edge->to])) continue;
            auto candidate = firstMove(position, *edge, safe, tracks, goal, ready, service, limit);
            while (candidate) {
                const Position& to = candidate->position;
                const auto& exits = grid.moves(to.node);
                // Entering a non-goal cell with no possible exit in this
                // window cannot yield a route, even by waiting inside it.
                if (to.node == goal || std::any_of(exits.begin(), exits.end(), [&](const auto& exit) {
                    return exit && std::isfinite(distance[exit->to]) &&
                           firstMove(to, *exit, safe, tracks, goal, ready, service, limit).has_value();
                })) {
                    result.moves[a] = candidate;
                    break;
                }
                candidate = firstMove(position, *edge, safe, tracks, goal, ready, service, limit,
                                      to.window + 1);
            }
        }
        const double waitUntil = position.time + waitStep;
        if (waitUntil + clearance <= std::min(limit, safe[position.node][position.window].end)) {
            result.moves[gridWait] = Move{{position.node, position.window, waitUntil}, waitUntil, -1};
        }
        for (int a = 0; a < gridActionCount; ++a) {
            if (!result.moves[a]) continue;
            const auto& move = *result.moves[a];
            const auto& to = move.position;
            result.legal[a] = true;
            const int i = 7 + a * 5;
            result.features[i] = 1;
            result.features[i + 1] = scaled(move.departure - position.time, 60);
            result.features[i + 2] = scaled(to.time - position.time, 60);
            result.features[i + 3] = scaled(distance[to.node], 60);
            result.features[i + 4] = scaled(safe[to.node][to.window].end - to.time, 60);
        }
        return result;
    }

    // Exhaustive deterministic static transitions give the same optimality
    // backups as tabular Q-learning with alpha=1 and a fixed sweep schedule.
    const std::vector<QRow>& staticExpert(int goal, std::size_t nodes) {
        auto [it, inserted] = expert_.try_emplace(goal);
        if (!inserted) return it->second;
        auto& values = it->second;
        values.resize(nodes);
        std::vector<double> previous(nodes, 0.0), next(nodes, 0.0);
        for (std::size_t sweep = 0; sweep < nodes; ++sweep) {
            bool changed = false;
            for (std::size_t node = 0; node < nodes; ++node) {
                auto& row = values[node];
                row.fill(-never);
                if (int(node) == goal) continue;
                for (int action = 0; action < gridWait; ++action) {
                    const auto& edge = grid_.moves(int(node))[action];
                    if (edge) row[action] = -1.0 + 0.99 * previous[edge->to];
                }
                next[node] = *std::max_element(row.begin(), row.end());
                changed |= next[node] != previous[node];
            }
            previous.swap(next);
            if (!changed) break;
        }
        return values;
    }

    static int guide(const std::vector<QRow>& expert, int node, const DqnAgent::Mask& legal) {
        int best = -1;
        for (int a = 0; a < gridWait; ++a) {
            if (legal[a] && (best < 0 || expert[node][a] > expert[node][best])) best = a;
        }
        return best;
    }

    double moveEnergy(const Position& from, const Move& move, double end,
                      double service, RoutePhase phase) const {
        if (!battery_.enabled()) return 0.0;
        const double travel = move.track < 0 ? 0.0 : move.position.time - move.departure;
        const double waiting = std::max(0.0, end - from.time - travel - service);
        const bool loaded = phase == RoutePhase::Delivery;
        return battery_.energy(loaded ? 0.0 : travel, loaded ? travel : 0.0, service, waiting);
    }

    static double coverage(const std::vector<Booking>& windows, double begin, double end) {
        double covered = 0.0;
        for (const auto& window : windows) {
            if (window.begin >= end) break;
            covered += std::max(0.0, std::min(window.end, end) - std::max(window.begin, begin));
        }
        return std::clamp(covered / (end - begin), 0.0, 1.0);
    }

    static double trafficCost(const Search& search, const Position& from, const Move& move) {
        constexpr double lookahead = 20.0;
        const double wait = std::clamp((move.departure - from.time - clearance) / 6.0, 0.0, 1.0);
        const double track = coverage(search.tracks[move.track], move.departure, move.departure + lookahead);
        const double arrival = move.position.time;
        const double node = 1.0 - coverage(search.safe[move.position.node], arrival, arrival + lookahead);
        return 0.5 * wait + 0.25 * (track + node);
    }

    bool findPath(Search& search, const Position& from, double moving, double usableWh, Path& path) const {
        if (from.node == search.goal) return true;
        if (search.remaining == 0) return false;
        auto& labels = search.labels[from.node][from.window];
        if (std::any_of(labels.begin(), labels.end(), [&](const Label& label) {
            return label.time <= from.time && label.moving <= moving;
        })) return false;
        labels.erase(std::remove_if(labels.begin(), labels.end(), [&](const Label& label) {
            return from.time <= label.time && moving <= label.moving;
        }), labels.end());
        labels.push_back({from.time, moving});
        --search.remaining;
        const auto observation = observe(search.graph, search.grid, from, search.safe, search.tracks,
                                         search.distance, search.goal, search.start, search.ready,
                                         search.service, search.limit, search.phase, usableWh);
        auto q = agent_.qValues(observation.features);
        for (double& value : q) {
            if (!std::isfinite(value)) value = -never;
        }
        if (trafficWeight_ > 0.0) {
            for (int a = 0; a < gridWait; ++a) {
                if (observation.moves[a]) q[a] -= trafficWeight_ * trafficCost(search, from, *observation.moves[a]);
            }
        }
        std::array<int, gridWait> directions{0, 1, 2, 3};
        std::stable_sort(directions.begin(), directions.end(), [&](int a, int b) { return q[a] > q[b]; });
        for (const int direction : directions) {
            const auto& edge = search.grid.moves(from.node)[direction];
            if (!observation.moves[direction]) continue;
            const double moved = moving + edge->seconds;
            if (moved + search.distance[edge->to] > search.movingLimit + 1e-8) continue;
            auto move = observation.moves[direction];
            while (move) {
                const auto to = move->position;
                const double lower = finishAt(to.time + search.withClearance[to.node],
                                              search.ready, search.service);
                if (lower > search.limit + 1e-8) break;
                const bool arrived = to.node == search.goal;
                const double end = arrived ? finishAt(to.time, search.ready, search.service) : to.time;
                const double handling = arrived ? search.service : 0.0;
                path.back().departure = move->departure;
                path.push_back({to.node, to.time, end, move->track});
                if (findPath(search, to, moved, usableWh - moveEnergy(from, *move, end, handling, search.phase),
                             path)) {
                    return true;
                }
                path.pop_back();
                if (search.remaining == 0) return false;
                move = firstMove(from, *edge, search.safe, search.tracks, search.goal, search.ready,
                                 search.service, search.limit, to.window + 1);
            }
        }
        return false;
    }

    std::optional<Path> infer(const Graph& graph, const GridMap& grid, const Windows& safe,
                              const Windows& tracks, const std::vector<double>& distance,
                              const Position& start, int goal, double ready, double service,
                              double limit, RoutePhase phase, double usableWh) {
        const auto withClearance = routing_detail::distancesTo(graph, goal, clearance);
        const double lower = finishAt(start.time + withClearance[start.node], ready, service);
        // A narrow envelope avoids travel detours and waiting whenever the
        // reservations admit a near-shortest route. Relax both bounds as needed.
        const std::array<Label, 5> allowances{{{0.2, 0.0}, {2.0, 2.5}, {6.0, 5.0},
                                                {20.0, 12.0}, {never, never}}};
        for (const auto& allowance : allowances) {
            const double ceiling = std::min(limit, lower + allowance.time);
            const double movingLimit = distance[start.node] + allowance.moving;
            Search search{graph, grid, safe, tracks, distance, withClearance, goal, start.time, ready,
                          service, ceiling, movingLimit, phase, {}, 3 * graph.adj.size()};
            for (const auto& windows : safe) search.labels.emplace_back(windows.size());
            Path path{{start.node, start.time, start.time, -1}};
            if (findPath(search, start, 0.0, usableWh, path)) return path;
            if (allowance.time == never && search.remaining == 0) ++budgetFailures_;
        }
        return std::nullopt;
    }

    std::optional<Path> rollout(const Graph& graph, const GridMap& grid,
                                const Reservations& reservations, int start, int goal,
                                double now, double ready, double service, RoutePhase phase,
                                double usableWh, int ignoreOwner) {
        const auto count = static_cast<int>(graph.adj.size());
        if (start < 0 || goal < 0 || start >= count || goal >= count ||
            reservations.nodes.size() != graph.adj.size() || !std::isfinite(now) ||
            !std::isfinite(ready) || !std::isfinite(service) || !std::isfinite(usableWh) ||
            now < 0 || service < 0) return std::nullopt;
        const auto distance = routing_detail::distancesTo(graph, goal);
        if (!std::isfinite(distance[start])) return std::nullopt;
        const double limit = std::max(now + 120 + 4 * distance[start], finishAt(now, ready, service));
        const auto safe = freeWindows(reservations.nodes, now, ignoreOwner);
        const auto tracks = future(reservations.tracks, now, ignoreOwner);
        const auto startWindow = std::find_if(safe[start].begin(), safe[start].end(), [&](const Booking& window) {
            return window.begin <= now && now + clearance <= window.end;
        });
        if (startWindow == safe[start].end()) return std::nullopt;
        if (start == goal) {
            const double end = finishAt(now, ready, service);
            if (end <= std::min(limit, startWindow->end)) return Path{{start, now, end, -1}};
            return std::nullopt;
        }
        Position position{start, std::size_t(startWindow - safe[start].begin()), now};
        if (!training_) {
            return infer(graph, grid, safe, tracks, distance, position, goal, ready, service,
                         limit, phase, usableWh);
        }
        Path path{{start, now, now, -1}};
        const auto* expert = training_ && agent_.improved() ? &staticExpert(goal, graph.adj.size()) : nullptr;
        auto current = observe(graph, grid, position, safe, tracks, distance,
                               goal, now, ready, service, limit, phase, usableWh);
        const std::size_t maxSteps = 3 * graph.adj.size();
        for (std::size_t step = 0; step < maxSteps; ++step) {
            const int action = agent_.choose(current.features, current.legal,
                                            expert ? guide(*expert, position.node, current.legal) : -1, training_);
            if (action < 0) return std::nullopt;
            const auto& move = *current.moves.at(action);
            const auto next = move.position;
            const bool arrived = next.node == goal;
            const double end = arrived ? finishAt(next.time, ready, service) : next.time;
            const double delta = end - position.time;
            const double handling = arrived ? service : 0.0;
            const double wh = moveEnergy(position, move, end, handling, phase);
            usableWh -= wh;

            if (action != gridWait) {
                path.back().departure = move.departure;
                path.push_back({next.node, next.time, end, move.track});
            }
            Observation following;
            if (!arrived && step + 1 < maxSteps) {
                following = observe(graph, grid, next, safe, tracks, distance,
                                    goal, now, ready, service, limit, phase, usableWh);
            }
            const bool done = arrived || std::none_of(following.legal.begin(), following.legal.end(),
                                                      [](bool legal) { return legal; });
            if (training_) {
                const double discount = std::pow(0.99, delta);
                const double shape = agent_.improved() ? 0.2 *
                    (distance[position.node] - (done ? 0.0 : discount * distance[next.node])) / 10.0 : 0.0;
                const double reward = -delta / 10.0 - 0.25 * wh + shape +
                                      (arrived ? 5.0 : done ? -5.0 : 0.0);
                agent_.observe({current.features, action, reward, following.features,
                                following.legal, done, discount});
            }
            if (arrived) return path;
            if (done) {
                if (step + 1 == maxSteps) ++budgetFailures_;
                return std::nullopt;
            }
            position = next;
            current = std::move(following);
        }
        return std::nullopt;
    }
};
}
