#pragma once

#include "layout.hpp"

#include <array>
#include <cstdint>
#include <limits>
#include <ostream>

namespace pv {

inline constexpr int gridActionCount = 5;
inline constexpr int gridWait = 4;

class GridMap {
public:
    using Moves = std::array<std::optional<Edge>, gridWait>;

    explicit GridMap(const Graph& graph) {
        if (graph.xy.empty() || graph.xy.size() != graph.adj.size()) {
            throw std::invalid_argument("grid needs one coordinate per node");
        }
        coordinates_.reserve(graph.xy.size());
        for (const auto& [x, y] : graph.xy) {
            coordinates_.emplace_back(gridCoordinate(x), gridCoordinate(y));
        }
        auto [minX, minY] = coordinates_.front();
        int maxX = minX;
        int maxY = minY;
        for (const auto& [x, y] : coordinates_) {
            minX = std::min(minX, x);
            minY = std::min(minY, y);
            maxX = std::max(maxX, x);
            maxY = std::max(maxY, y);
        }
        originX_ = minX;
        originY_ = minY;
        const auto width = std::int64_t(maxX) - minX + 1;
        const auto height = std::int64_t(maxY) - minY + 1;
        constexpr std::int64_t maxCells = 4'000'000;
        if (width > maxCells / height) throw std::invalid_argument("grid exceeds cell limit");
        width_ = static_cast<int>(width);
        height_ = static_cast<int>(height);
        cells_.assign(static_cast<std::size_t>(width * height), -1);
        moves_.resize(graph.adj.size());
        for (std::size_t node = 0; node < coordinates_.size(); ++node) {
            const auto [x, y] = coordinates_[node];
            int& cell = cells_[index(x - originX_, y - originY_)];
            if (cell >= 0) throw std::invalid_argument("multiple nodes share one grid cell");
            cell = static_cast<int>(node);
        }

        std::map<std::pair<int, int>, int> physicalTracks;
        std::map<int, std::pair<int, int>> trackEndpoints;
        for (std::size_t from = 0; from < graph.adj.size(); ++from) {
            const auto [x, y] = coordinates_[from];
            for (const auto& edge : graph.adj[from]) {
                if (edge.to < 0 || std::size_t(edge.to) >= coordinates_.size() || edge.track < 0 ||
                    !std::isfinite(edge.seconds) || edge.seconds <= 0) {
                    throw std::invalid_argument("invalid grid edge");
                }
                const auto [nextX, nextY] = coordinates_[edge.to];
                const int action = direction(std::int64_t(nextX) - x, std::int64_t(nextY) - y);
                auto& move = moves_[from][action];
                if (move) throw std::invalid_argument("duplicate edge in one grid direction");
                const std::pair<int, int> endpoints{std::min(int(from), edge.to),
                                                    std::max(int(from), edge.to)};
                const auto [physical, newPhysical] = physicalTracks.emplace(endpoints, edge.track);
                const auto [track, newTrack] = trackEndpoints.emplace(edge.track, endpoints);
                if ((!newPhysical && physical->second != edge.track) ||
                    (!newTrack && track->second != endpoints)) {
                    throw std::invalid_argument("inconsistent physical grid track");
                }
                move = edge;
            }
        }
    }

    int width() const { return width_; }
    int height() const { return height_; }
    int originX() const { return originX_; }
    int originY() const { return originY_; }

    int nodeAt(int x, int y) const {
        const auto column = std::int64_t(x) - originX_;
        const auto row = std::int64_t(y) - originY_;
        if (column < 0 || column >= width_ || row < 0 || row >= height_) return -1;
        return cells_[index(static_cast<int>(column), static_cast<int>(row))];
    }

    // Action order is north, east, south, west. Waiting uses gridWait and is
    // validated against node bookings rather than a road in this array.
    const Moves& moves(int node) const { return moves_.at(node); }

    void writeCsv(std::ostream& out, const Layout* layout = nullptr) const {
        struct Label {
            const char* kind = "road";
            int machine = -1;
            int stage = -1;
            int line = -1;
        };
        std::vector<Label> labels(coordinates_.size());
        if (layout) {
            labels.at(layout->raw).kind = "raw";
            labels.at(layout->finished).kind = "finished";
            for (const int parking : layout->parking) labels.at(parking).kind = "parking";
            for (std::size_t i = 0; i < layout->machines.size(); ++i) {
                const auto& m = layout->machines[i];
                labels.at(m.input) = {"machine_input", static_cast<int>(i), m.stage, m.line};
                labels.at(m.output) = {"machine_output", static_cast<int>(i), m.stage, m.line};
            }
        }

        const auto previousPrecision = out.precision(std::numeric_limits<double>::max_digits10);
        out << "x,y,node,kind,machine,stage,line,north,east,south,west,"
               "north_track,east_track,south_track,west_track,"
               "north_seconds,east_seconds,south_seconds,west_seconds\n";
        for (int row = 0; row < height_; ++row) {
            for (int column = 0; column < width_; ++column) {
                const int node = cells_[index(column, row)];
                out << originX_ + column << ',' << originY_ + row << ',' << node;
                if (node < 0) {
                    out << ",blocked,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,,,,\n";
                    continue;
                }
                const auto& label = labels[node];
                out << ',' << label.kind << ',' << label.machine << ',' << label.stage << ',' << label.line;
                const auto& roads = moves_[node];
                for (const auto& road : roads) out << ',' << (road ? road->to : -1);
                for (const auto& road : roads) out << ',' << (road ? road->track : -1);
                for (const auto& road : roads) {
                    out << ',';
                    if (road) out << road->seconds;
                }
                out << '\n';
            }
        }
        out.precision(previousPrecision);
    }

private:
    int originX_ = 0;
    int originY_ = 0;
    int width_ = 0;
    int height_ = 0;
    std::vector<std::pair<int, int>> coordinates_;
    std::vector<int> cells_;
    std::vector<Moves> moves_;

    std::size_t index(int column, int row) const {
        return std::size_t(row) * width_ + column;
    }

    static int gridCoordinate(double coordinate) {
        if (!std::isfinite(coordinate) || std::trunc(coordinate) != coordinate ||
            coordinate < std::numeric_limits<int>::min() || coordinate > std::numeric_limits<int>::max()) {
            throw std::invalid_argument("grid coordinate must be an integer");
        }
        return static_cast<int>(coordinate);
    }

    static int direction(std::int64_t dx, std::int64_t dy) {
        if (dx == 0 && dy == -1) return 0;
        if (dx == 1 && dy == 0) return 1;
        if (dx == 0 && dy == 1) return 2;
        if (dx == -1 && dy == 0) return 3;
        throw std::invalid_argument("grid edges must join adjacent cardinal cells");
    }
};

}  // namespace pv
