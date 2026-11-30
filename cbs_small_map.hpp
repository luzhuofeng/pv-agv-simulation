#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <queue>
#include <stdexcept>
#include <utility>
#include <vector>

namespace pv::cbs {

using Graph = std::vector<std::vector<int>>;
using Path = std::vector<int>;

struct Agent {
    int start;
    int goal;
};

enum class Status { Solved, NoSolutionWithinHorizon, ExpansionLimit };

struct Result {
    Status status;
    std::vector<Path> paths;
    std::size_t expanded;
};

// A vertex conflict has the same from/to value. An edge conflict describes
// the first agent's move and records the time at the end of that move.
struct Conflict {
    std::size_t first;
    std::size_t second;
    int time;
    int from;
    int to;
};

inline std::optional<Conflict> firstConflict(const std::vector<Path>& paths) {
    std::size_t steps = 0;
    for (const auto& path : paths) {
        if (path.empty()) throw std::invalid_argument("CBS path cannot be empty");
        steps = std::max(steps, path.size());
    }
    const auto at = [&paths](std::size_t agent, std::size_t time) {
        const auto& path = paths[agent];
        return path[std::min(time, path.size() - 1)];
    };
    for (std::size_t time = 0; time < steps; ++time) {
        for (std::size_t i = 0; i < paths.size(); ++i) {
            for (std::size_t j = i + 1; j < paths.size(); ++j) {
                const int a = at(i, time);
                const int b = at(j, time);
                if (a == b) return Conflict{i, j, int(time), a, a};
                if (time > 0 && at(i, time - 1) == b && at(j, time - 1) == a) {
                    return Conflict{i, j, int(time), b, a};
                }
            }
        }
    }
    return std::nullopt;
}

namespace detail {

struct Constraint {
    int time;
    int from; // -1 denotes a vertex constraint.
    int to;
};

inline std::optional<Path> shortestPath(const Graph& graph, Agent agent, int horizon,
                                        const std::vector<Constraint>& constraints) {
    const auto blocked = [&constraints](int from, int to, int time) {
        return std::any_of(constraints.begin(), constraints.end(),
                           [=](const Constraint& c) {
            return c.time == time && c.to == to && (c.from == -1 || c.from == from);
        });
    };
    if (blocked(-1, agent.start, 0)) return std::nullopt;

    // Reaching the goal is final only when staying there satisfies every
    // later constraint. Goal occupancy persists after the returned path ends.
    int lastGoalRestriction = -1;
    for (const auto& c : constraints) {
        if (c.to == agent.goal && (c.from == -1 || c.from == agent.goal)) {
            lastGoalRestriction = std::max(lastGoalRestriction, c.time);
        }
    }
    const std::size_t width = graph.size();
    const std::size_t layers = std::size_t(horizon) + 1;
    if (layers > std::numeric_limits<std::size_t>::max() / width) {
        throw std::length_error("CBS search space is too large");
    }
    const auto unseen = std::numeric_limits<std::size_t>::max();
    std::vector<std::size_t> parent(layers * width, unseen);
    std::queue<std::size_t> queue;
    const auto start = std::size_t(agent.start);
    parent[start] = start;
    queue.push(start);
    while (!queue.empty()) {
        const auto state = queue.front();
        queue.pop();
        const int time = int(state / width);
        const int vertex = int(state % width);
        if (vertex == agent.goal && time >= lastGoalRestriction) {
            Path path;
            for (auto cur = state;; cur = parent[cur]) {
                path.push_back(int(cur % width));
                if (cur == start) break;
            }
            std::reverse(path.begin(), path.end());
            return path;
        }
        if (time == horizon) continue;
        const auto enqueue = [&](int next) {
            const auto target = std::size_t(time + 1) * width + std::size_t(next);
            if (parent[target] == unseen && !blocked(vertex, next, time + 1)) {
                parent[target] = state;
                queue.push(target);
            }
        };
        for (int next : graph[vertex]) enqueue(next);
        enqueue(vertex);
    }
    return std::nullopt;
}

struct SearchNode {
    std::vector<std::vector<Constraint>> constraints;
    std::vector<Path> paths;
    std::uint64_t cost = 0;
    std::uint64_t insertionOrder = 0;
};

struct HigherCost {
    bool operator()(const SearchNode& a, const SearchNode& b) const {
        return std::pair{a.cost, a.insertionOrder} > std::pair{b.cost, b.insertionOrder};
    }
};

} // namespace detail

// Classic CBS on a discrete, unit-duration graph. Move and wait take one
// step. The cost is the sum of final arrival times. The horizon and budget
// bound this reference solver to small controlled comparison scenarios.
inline Result solve(const Graph& graph, const std::vector<Agent>& agents,
                    int horizon, std::size_t expansionLimit = 10000) {
    if (horizon < 0 || graph.empty() ||
        graph.size() > std::size_t(std::numeric_limits<int>::max())) {
        throw std::invalid_argument("CBS requires a valid graph and a nonnegative horizon");
    }
    const auto valid = [&graph](int v) { return v >= 0 && std::size_t(v) < graph.size(); };
    for (const auto& edges : graph) {
        for (int to : edges) {
            if (!valid(to)) throw std::invalid_argument("CBS edge references an unknown vertex");
        }
    }
    for (const auto& agent : agents) {
        if (!valid(agent.start) || !valid(agent.goal)) {
            throw std::invalid_argument("CBS agent references an unknown vertex");
        }
    }

    detail::SearchNode root;
    root.constraints.resize(agents.size());
    std::vector<bool> usedStarts(graph.size());
    std::vector<bool> usedGoals(graph.size());
    for (const auto& agent : agents) {
        if (usedStarts[agent.start] || usedGoals[agent.goal]) {
            return {Status::NoSolutionWithinHorizon, {}, 0};
        }
        usedStarts[agent.start] = true;
        usedGoals[agent.goal] = true;
        auto path = detail::shortestPath(graph, agent, horizon, {});
        if (!path) return {Status::NoSolutionWithinHorizon, {}, 0};
        root.cost += path->size() - 1;
        root.paths.push_back(std::move(*path));
    }
    std::priority_queue<detail::SearchNode, std::vector<detail::SearchNode>, detail::HigherCost> open;
    open.push(std::move(root));
    std::size_t expanded = 0;
    std::uint64_t insertionOrder = 0;
    while (!open.empty() && expanded < expansionLimit) {
        auto node = open.top();
        open.pop();
        ++expanded;
        const auto conflict = firstConflict(node.paths);
        if (!conflict) return {Status::Solved, std::move(node.paths), expanded};
        const bool vertex = conflict->from == conflict->to;
        for (std::size_t agent : {conflict->first, conflict->second}) {
            auto child = node;
            const bool first = agent == conflict->first;
            const int from = first ? conflict->from : conflict->to;
            const int to = first ? conflict->to : conflict->from;
            auto& restrictions = child.constraints[agent];
            restrictions.push_back({conflict->time, vertex ? -1 : from, to});
            auto route = detail::shortestPath(graph, agents[agent], horizon, restrictions);
            if (!route) continue;
            child.cost -= child.paths[agent].size() - 1;
            child.cost += route->size() - 1;
            child.paths[agent] = std::move(*route);
            child.insertionOrder = ++insertionOrder;
            open.push(std::move(child));
        }
    }
    return {open.empty() ? Status::NoSolutionWithinHorizon : Status::ExpansionLimit, {}, expanded};
}

} // namespace pv::cbs
