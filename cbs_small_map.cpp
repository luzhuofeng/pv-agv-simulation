#include "cbs_small_map.hpp"

#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {

using namespace pv::cbs;

void require(bool condition, std::string_view message) {
    if (!condition) throw std::runtime_error(std::string(message));
}

void demonstrate(std::string_view name, const Graph& graph,
                 const std::vector<Agent>& agents, const std::vector<Path>& independent,
                 bool vertexConflict, int bestCost) {
    const auto initial = firstConflict(independent);
    require(initial.has_value(), "Independent plans must exhibit the expected conflict");
    require((initial->from == initial->to) == vertexConflict, "Wrong initial conflict type");
    const auto result = solve(graph, agents, 8);
    require(result.status == Status::Solved, "CBS must solve the comparison case");
    require(result.paths.size() == agents.size(), "Missing vehicle path");
    require(!firstConflict(result.paths), "CBS result still conflicts");
    int cost = 0;
    std::cout << name << ": independent "
              << (vertexConflict ? "vertex" : "opposing-edge")
              << " conflict at t=" << initial->time << '\n';
    for (std::size_t i = 0; i < result.paths.size(); ++i) {
        const auto& path = result.paths[i];
        require(path.front() == agents[i].start && path.back() == agents[i].goal,
                "Wrong path endpoint");
        cost += int(path.size() - 1);
        std::cout << "  V" << i + 1 << ':';
        for (std::size_t t = 0; t < path.size(); ++t) {
            if (t > 0 && path[t] != path[t - 1]) {
                const auto& edges = graph[path[t - 1]];
                require(std::find(edges.begin(), edges.end(), path[t]) != edges.end(),
                        "Path illegally traverses a directed edge");
            }
            std::cout << ' ' << path[t];
        }
        std::cout << '\n';
    }
    require(cost == bestCost, "Wrong sum of arrival times on small case");
    std::cout << "  CBS sum=" << cost << ", expanded=" << result.expanded << '\n';
}

} // namespace

int main() {
    try {
        const Graph cross{{1}, {0, 2, 3, 4}, {1}, {1}, {1}};
        demonstrate("crossing", cross, {{0, 2}, {3, 4}}, {{0, 1, 2}, {3, 1, 4}}, true, 5);
        const Graph triangle{{1, 2}, {0, 2}, {0, 1}};
        demonstrate("narrow passage with detour", triangle, {{0, 1}, {1, 0}},
                    {{0, 1}, {1, 0}}, false, 3);
        demonstrate("persistent goal occupancy", cross, {{1, 1}, {0, 2}},
                    {{1}, {0, 1, 2}}, true, 4);
        require(solve(triangle, {{0, 1}, {1, 0}}, 1).status == Status::NoSolutionWithinHorizon,
                "A one-step horizon must reject the swap");
        require(solve(triangle, {{0, 1}, {1, 0}}, 8, 1).status == Status::ExpansionLimit,
                "An exhausted search budget must report a separate status");
        require(solve(Graph{{1}, {}}, {{1, 0}}, 8).status == Status::NoSolutionWithinHorizon,
                "Directed reachability must be respected");
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
