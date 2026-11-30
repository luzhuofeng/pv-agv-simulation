#pragma once

#include "routing.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <map>
#include <queue>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace pv {

struct MachineSpec {
    int stage;
    int input;
    int output;
    double processing;
    int outputCapacity;
    int line = 0;
    int initialTrays = 2;
};

struct Layout {
    Graph graph;
    std::vector<MachineSpec> machines;
    int raw = -1;
    int finished = -1;
    int tracks = 0;
    std::vector<int> parking;
};

inline Layout loadLayout(const std::string& path, double speed) {
    if (!std::isfinite(speed) || speed <= 0.0) {
        throw std::invalid_argument("AGV speed must be finite and positive");
    }
    std::ifstream input(path);
    if (!input) {
        throw std::runtime_error("Cannot open layout: " + path);
    }

    Layout layout;
    using Coordinate = std::pair<int, int>;
    std::map<Coordinate, int> nodes;
    std::map<std::pair<int, int>, int> tracks;
    std::set<std::pair<int, int>> directedEdges;
    auto node = [&](int x, int y) {
        const Coordinate coordinate{x, y};
        const auto found = nodes.find(coordinate);
        if (found != nodes.end()) {
            return found->second;
        }
        const int id = static_cast<int>(layout.graph.xy.size());
        nodes.emplace(coordinate, id);
        layout.graph.xy.emplace_back(static_cast<double>(x), static_cast<double>(y));
        layout.graph.adj.emplace_back();
        return id;
    };
    auto edge = [&](int from, int to) {
        const auto physical = std::minmax(from, to);
        const std::pair<int, int> key{physical.first, physical.second};
        const auto result = tracks.emplace(key, static_cast<int>(tracks.size()));
        if (directedEdges.emplace(from, to).second) {
            layout.graph.adj[from].push_back(Edge{to, 1.0 / speed, result.first->second});
        }
    };

    std::string line;
    int lineNumber = 0;
    while (std::getline(input, line)) {
        ++lineNumber;
        const auto comment = line.find('#');
        if (comment != std::string::npos) {
            line.erase(comment);
        }
        std::istringstream stream(line);
        std::string kind;
        if (!(stream >> kind)) {
            continue;
        }
        auto invalid = [&]() {
            return std::runtime_error("Invalid layout line " + std::to_string(lineNumber));
        };

        if (kind == "ROW" || kind == "COL") {
            int fixed, first, last;
            std::string direction;
            if (!(stream >> fixed >> first >> last >> direction) || first >= last ||
                (kind == "ROW" && direction != "EAST" && direction != "WEST" && direction != "BOTH") ||
                (kind == "COL" && direction != "SOUTH" && direction != "NORTH" && direction != "BOTH")) {
                throw invalid();
            }
            for (int position = first; position < last; ++position) {
                const int a = kind == "ROW" ? node(position, fixed) : node(fixed, position);
                const int b = kind == "ROW" ? node(position + 1, fixed) : node(fixed, position + 1);
                if (direction == "BOTH") {
                    edge(a, b);
                    edge(b, a);
                } else if (direction == "EAST" || direction == "SOUTH") {
                    edge(a, b);
                } else {
                    edge(b, a);
                }
            }
        } else if (kind == "SPUR") {
            int x, first, last;
            if (!(stream >> x >> first >> last) || last != first + 1) {
                throw invalid();
            }
            const int a = node(x, first);
            const int b = node(x, last);
            edge(a, b);
            edge(b, a);
        } else if (kind == "MACHINE") {
            int stage, ix, iy, ox, oy, capacity;
            int lineId = 0, initialTrays = 2;
            double seconds;
            if (!(stream >> stage >> ix >> iy >> ox >> oy >> seconds >> capacity) ||
                stage < 0 || stage >= 5 || !std::isfinite(seconds) || seconds <= 0 || capacity <= 0) {
                throw invalid();
            }
            stream >> std::ws;
            if (!stream.eof()) {
                if (!(stream >> lineId) || lineId < 0) throw invalid();
                stream >> std::ws;
                if (!stream.eof() && (!(stream >> initialTrays) || initialTrays < 0)) throw invalid();
            }
            layout.machines.push_back({stage, node(ix, iy), node(ox, oy), seconds, capacity,
                                       lineId, initialTrays});
        } else if (kind == "RAW" || kind == "FINISHED" || kind == "PARK") {
            int x, y;
            if (!(stream >> x >> y)) {
                throw invalid();
            }
            const int id = node(x, y);
            if (kind == "RAW") {
                if (layout.raw != -1) throw invalid();
                layout.raw = id;
            } else if (kind == "FINISHED") {
                if (layout.finished != -1) throw invalid();
                layout.finished = id;
            } else {
                layout.parking.push_back(id);
            }
        } else {
            throw invalid();
        }
        std::string extra;
        if (stream >> extra) {
            throw invalid();
        }
    }
    layout.tracks = static_cast<int>(tracks.size());
    if (layout.raw < 0 || layout.finished < 0 || layout.machines.empty() || layout.parking.empty()) {
        throw std::runtime_error("Layout is missing required endpoints or machines");
    }
    std::set<int> endpoints{layout.raw, layout.finished};
    if (layout.raw == layout.finished) {
        throw std::runtime_error("Raw and finished endpoints must differ");
    }
    for (const auto& machine : layout.machines) {
        if (!endpoints.insert(machine.input).second || !endpoints.insert(machine.output).second) {
            throw std::runtime_error("Machine endpoints must be unique");
        }
    }
    for (const int parking : layout.parking) {
        if (!endpoints.insert(parking).second) {
            throw std::runtime_error("Parking endpoints must be unique");
        }
    }
    // Both directions are checked so every location can reach and be reached
    // from every other location in the directed network.
    std::vector<std::vector<int>> reverse(layout.graph.adj.size());
    for (std::size_t from = 0; from < layout.graph.adj.size(); ++from) {
        for (const auto& link : layout.graph.adj[from]) {
            reverse[link.to].push_back(static_cast<int>(from));
        }
    }
    auto reachable = [&](bool backwards) {
        std::vector<bool> seen(layout.graph.adj.size(), false);
        std::queue<int> pending;
        pending.push(layout.raw);
        seen[layout.raw] = true;
        while (!pending.empty()) {
            const int current = pending.front();
            pending.pop();
            auto visit = [&](int next) {
                if (!seen[next]) {
                    seen[next] = true;
                    pending.push(next);
                }
            };
            if (backwards) {
                for (const int next : reverse[current]) visit(next);
            } else {
                for (const auto& link : layout.graph.adj[current]) visit(link.to);
            }
        }
        return std::all_of(seen.begin(), seen.end(), [](bool value) { return value; });
    };
    if (!reachable(false) || !reachable(true)) {
        throw std::runtime_error("Layout is not strongly connected");
    }
    return layout;
}

}  // namespace pv
