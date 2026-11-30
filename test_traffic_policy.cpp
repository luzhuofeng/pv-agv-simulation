#include "routing.hpp"

#include <cmath>
#include <iostream>

int main() {
    using namespace pv;
    // The short path uses a heavily booked edge. Its next free slot is now,
    // so the choice changes because of predicted load rather than a collision.
    Graph graph{{{{1, 1, 0}, {2, 1.2, 2}}, {{3, 1, 1}}, {{3, 1.2, 3}}, {}}, {}};
    Reservations reservations(4, 4);
    reservations.tracks[0].push_back({2, 8, 7});
    const auto baseline = plan(graph, reservations, 0, 3, 0, 0, 0, true);
    const auto detour = plan(graph, reservations, 0, 3, 0, 0, 0, true, -1,
                             TrafficPolicy{4.0, 10.0});
    if (!baseline || !detour || baseline->at(1).node != 1 || detour->at(1).node != 2 ||
        std::abs(detour->at(1).arrival - 1.3) > 1e-8) {
        std::cerr << "load-aware search did not select the expected alternative\n";
        return 1;
    }

    Graph corridor{{{{1, 1, 0}}, {{0, 1, 0}}}, {}};
    Reservations gate(2, 1);
    gate.tracks[0].push_back({1, 2, 4});
    const TrafficPolicy metered{0.0, 30.0, 0, 3.0};
    const auto queued = plan(corridor, gate, 1, 0, 2.1, 2.1, 0, true, -1, metered);
    if (!queued || std::abs(queued->front().departure - 4.0) > 1e-8 ||
        std::abs(queued->back().arrival - 5.0) > 1e-8) {
        std::cerr << "an expired booking must still enforce its entrance headway\n";
        return 1;
    }

    Graph corner{{{{1, 1, 0}}, {{2, 1, 1}, {0, 1, 0}}, {}},
                 {{0, 0}, {1, 0}, {1, 1}}};
    Reservations turnReservations(3, 2);
    const auto near = [](double a, double b) { return std::abs(a - b) < 1e-8; };
    for (const bool useHeuristic : {false, true}) {
        const TurnPolicy turns{2 / routing_detail::pi, useHeuristic};
        const auto right = plan(corner, turnReservations, 0, 2, 0, 0, 0,
                                true, -1, {}, 0, turns);
        const auto reverse = plan(corner, turnReservations, 1, 0, 0, 0, 0,
                                  true, -1, {}, 0, turns, 0);
        const auto arrived = plan(corner, turnReservations, 1, 1, 0, 0, 0,
                                  true, -1, {}, 0, turns, 0);
        if (!right || right->size() != 3 || !near(right->front().turnSeconds, 0) ||
            !near(right->at(1).turnSeconds, 1) || !near(right->back().arrival, 3.2) ||
            !reverse || !near(reverse->front().turnSeconds, 2) ||
            !near(reverse->front().departure, 2.1) ||
            !arrived || !near(arrived->front().departure, 0.1)) {
            std::cerr << "turn duration or heading propagation is incorrect\n";
            return 1;
        }
        Reservations queuedTurn(3, 2);
        queuedTurn.tracks[1].push_back({0, 4, 7});
        const auto wait = plan(corner, queuedTurn, 1, 2, 0, 0, 0,
                               true, -1, {}, 0, turns, 0);
        queuedTurn.nodes[1].push_back({0.5, 6, 7});
        const auto blocked = plan(corner, queuedTurn, 1, 2, 0, 0, 0,
                                  true, -1, {}, 0, turns, 0);
        if (!wait || !near(wait->front().departure, 4) ||
            !near(wait->front().turnSeconds, 1) || blocked) {
            std::cerr << "turn did not fit the node or track reservation window\n";
            return 1;
        }
    }
}
