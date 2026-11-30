#include "dqn_route.hpp"

#include <cstdio>
#include <iostream>

namespace {

using namespace pv;

constexpr int north = 0;
constexpr int east = 1;
constexpr int west = 3;
constexpr int sharedTrack = 0;
constexpr int otherVehicle = 17;

void require(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

struct Checkpoint {
    const std::string file = "dqn_components_fixture.tmp";
    ~Checkpoint() { std::remove(file.c_str()); }
};

// Make a version 1 inference checkpoint with all hidden activations zero.
// Constant logits force the same action preferences regardless of features.
void writeFixedPolicy(const std::string& file) {
    constexpr int hidden = 32;
    std::ofstream model(file);
    model << "PV-DQN 1 " << DqnAgent::featureCount << ' ' << hidden << ' '
          << DqnAgent::actionCount << " 1\n";
    const int zeroParameters = hidden * (DqnAgent::featureCount + 1 + DqnAgent::actionCount);
    for (int i = 0; i < zeroParameters; ++i) model << "0\n";
    model << "9\n4\n1\n3\n0\n";
    model.close();
    require(bool(model), "writing the fixed-policy fixture failed");
}

void modelChecks(const std::string& file) {
    writeFixedPolicy(file);
    DqnAgent improved(42);
    improved.load(file);
    const DqnAgent::Features state{};
    const DqnAgent::Mask eastOrWait{false, true, false, false, true};
    require(improved.choose(state, eastOrWait) == east, "inference chose a masked action");
    require(improved.choose(state, {}) == -1, "empty action mask needs a no-action result");
    for (int i = 0; i < 25; ++i) {
        const int action = improved.choose(state, eastOrWait, north, true);
        require(action == east || action == gridWait, "exploration or expert chose a masked action");
    }

    const auto fixed = improved.qValues(state);
    {
        std::ofstream corrupted(file, std::ios::app);
        corrupted << "unexpected\n";
    }
    bool rejected = false;
    try {
        improved.load(file);
    } catch (const std::runtime_error&) {
        rejected = true;
    }
    require(rejected && improved.qValues(state) == fixed, "corrupt checkpoint changed the loaded policy");

    for (bool enhanced : {false, true}) {
        DqnAgent learner(77, enhanced);
        const double before = learner.qValues(state)[east];
        for (int i = 0; i < 160; ++i) {
            learner.observe({state, east, 2.0, state, {}, true, 0.99});
        }
        const auto trained = learner.qValues(state);
        require(learner.samples() == 160 && learner.updates() > 0 && std::isfinite(learner.loss()),
                "synthetic transitions did not produce finite training updates");
        require(trained[east] > before, "terminal positive targets did not increase the trained action value");
        learner.save(file);
        DqnAgent reloaded(88, !enhanced);
        reloaded.load(file);
        require(reloaded.improved() == enhanced && reloaded.qValues(state) == trained,
                "checkpoint round trip did not preserve variant and predictions");
        require(reloaded.samples() == 0 && reloaded.updates() == 0,
                "inference checkpoint should start new replay and optimizer state");
    }
}

Graph shortCorridor(bool twoWay = true) {
    Graph graph{{{{1, 2.0, sharedTrack}}, {}, {}}, {{0, 0}, {1, 0}, {0, 1}}};
    if (twoWay) graph.adj[1].push_back({0, 2.0, sharedTrack});
    return graph;
}

void gridChecks() {
    const Graph graph = shortCorridor();
    const GridMap grid(graph);
    require(grid.width() == 2 && grid.height() == 2 && grid.nodeAt(1, 1) == -1,
            "unmapped grid cell must be blocked");
    require(grid.moves(0)[east] && grid.moves(1)[west] &&
            grid.moves(0)[east]->track == grid.moves(1)[west]->track,
            "two directions must map to the same physical track");
    const GridMap oneWay(shortCorridor(false));
    require(oneWay.moves(0)[east] && !oneWay.moves(1)[west], "grid introduced reverse travel on a one-way road");

    Graph splitTrack = graph;
    splitTrack.adj[1][0].track = 1;
    bool rejected = false;
    try {
        GridMap invalid(splitTrack);
    } catch (const std::invalid_argument&) {
        rejected = true;
    }
    require(rejected, "grid accepted separate tracks for opposite directions of one lane");
}

void routerChecks(const std::string& file) {
    const Graph graph = shortCorridor();
    const GridMap grid(graph);
    const BatteryModel battery{};
    DqnRouter router(graph, battery, 0, true, false);
    writeFixedPolicy(file);
    router.load(file);

    Reservations heldTrack(3, 1);
    heldTrack.tracks[sharedTrack].push_back({0, 8, otherVehicle});
    for (int start = 0; start <= 1; ++start) {
        const int goal = 1 - start;
        const auto route = router.plan(graph, grid, heldTrack, start, goal, 0, 0, 0,
                                       RoutePhase::Delivery, 0);
        require(route && route->size() == 2 && route->back().incomingTrack == sharedTrack,
                "router did not traverse the shared track in an allowed direction");
        require(route->front().departure == 8 && route->back().arrival == 10,
                "router failed to honor the track booking in one direction");
    }
    require(heldTrack.tracks[sharedTrack].size() == 1, "planning changed committed track bookings");

    Reservations blockedSource = heldTrack;
    blockedSource.nodes[0].push_back({0.5, 12, otherVehicle});
    require(!router.plan(graph, grid, blockedSource, 0, 1, 0, 0, 0, RoutePhase::Pickup, 0),
            "track wait overlapped another vehicle's source-node booking");

    Reservations parked(3, 1);
    parked.nodes[1].push_back({0, never, otherVehicle});
    require(!router.plan(graph, grid, parked, 0, 1, 0, 0, 0, RoutePhase::Return, 0),
            "router entered a destination occupied by a parked vehicle");
    require(router.plan(graph, grid, parked, 0, 1, 0, 0, 0, RoutePhase::Return, 0,
                        otherVehicle).has_value(), "router did not exclude the requested owner's booking");

    Reservations service(3, 1);
    const auto sameNode = router.plan(graph, grid, service, 0, 0, 0, 3, 2, RoutePhase::Pickup, 0);
    require(sameNode && sameNode->size() == 1 && sameNode->front().arrival == 0 &&
            sameNode->front().departure == 5 && sameNode->front().incomingTrack == -1,
            "start-equals-goal did not reserve its readiness and handling interval");
    service.nodes[0].push_back({4, 6, otherVehicle});
    require(!router.plan(graph, grid, service, 0, 0, 0, 3, 2, RoutePhase::Pickup, 0),
            "start-equals-goal accepted an overlapping handling interval");
    require(router.calls() == 7 && router.failures() == 3 && router.samples() == 0,
            "inference counters did not match route requests and outcomes");

    const Graph directedGraph = shortCorridor(false);
    const GridMap directedGrid(directedGraph);
    DqnRouter directedRouter(directedGraph, battery, 0, true, false);
    require(!directedRouter.plan(directedGraph, directedGrid, service, 1, 0, 0, 0, 0,
                                 RoutePhase::Return, 0), "router used a prohibited reverse road");
}

void routerBoundaryChecks(const std::string& file) {
    const Graph graph{{{{1, 1.0, 0}}, {{2, 1.0, 1}}, {}}, {{0, 0}, {1, 0}, {2, 0}}};
    const GridMap grid(graph);
    const BatteryModel battery{};
    DqnRouter router(graph, battery, 0, true, false);
    router.load(file);

    Reservations bookings(3, 2);
    bookings.nodes[0].push_back({0.9, 5, otherVehicle});
    bookings.nodes[1].push_back({1.25, 1.5, otherVehicle});
    bookings.tracks[1].push_back({0, 1.3, otherVehicle});
    const auto route = router.plan(graph, grid, bookings, 0, 2, 0, 0, 0, RoutePhase::Delivery, 0);
    require(route && route->size() == 3 && route->at(1).arrival >= 1.5,
            "router chose an earlier node window from which it could not leave before the next booking");

    const Reservations empty(3, 2);
    const auto sameNode = router.plan(graph, grid, empty, 0, 0, 0, 180, 2, RoutePhase::Pickup, 0);
    require(sameNode && sameNode->size() == 1 && sameNode->front().departure == 182,
            "start-equals-goal service was limited by the movement rollout budget");
    require(!router.plan(graph, grid, empty, -1, 0, 0, 0, 0, RoutePhase::Return, 0),
            "router accepted a negative start index");
    require(!router.plan(graph, grid, empty, 0, 3, 0, 0, 0, RoutePhase::Return, 0),
            "router accepted a goal outside the graph");
    const Reservations wrongSize(2, 2);
    require(!router.plan(graph, grid, wrongSize, 0, 2, 0, 0, 0, RoutePhase::Return, 0),
            "router accepted a reservation table without all nodes");
}

void routerBacktrackingChecks(const std::string& file) {
    // The fixed model ranks north first. Its branch stays locally legal for
    // two actions, but the last track into the goal is occupied indefinitely.
    const Graph graph{{{{1, 1.0, 0}, {4, 1.0, 1}}, {{2, 1.0, 2}}, {{3, 1.0, 3}},
                       {{5, 1.0, 4}}, {{5, 1.0, 5}}, {}},
                      {{0, 1}, {0, 0}, {1, 0}, {2, 0}, {1, 1}, {2, 1}}};
    const GridMap grid(graph);
    const BatteryModel battery{};
    DqnRouter router(graph, battery, 0, true, false);
    router.load(file);
    Reservations bookings(6, 6);
    bookings.tracks[4].push_back({0, never, otherVehicle});

    const auto route = router.plan(graph, grid, bookings, 0, 5, 0, 0, 0, RoutePhase::Delivery, 0);
    require(route && route->size() == 3 && route->front().node == 0 && route->at(1).node == 4 &&
            route->at(1).incomingTrack == 1 && route->back().node == 5 && route->back().incomingTrack == 5,
            "router failed to backtrack from its preferred dead end to the open east branch");
    require(std::abs(route->front().departure - 0.1) < 1e-12 &&
            std::abs(route->back().arrival - 2.2) < 1e-12,
            "backtracking leaked time from the discarded branch into the returned route");
    require(bookings.tracks[4].size() == 1 && bookings.tracks[1].empty() && bookings.tracks[5].empty(),
            "backtracking modified the caller's reservation table");
}


void verifyV3MovingDominance(const std::string& file) {
    // The preferred north branch reaches node 4 at 3.4 s with 3.0 s of
    // movement. The east branch reaches it at 3.6 s with 1.5 s of movement.
    // The permanently occupied direct suffix forces 3.0 s of further motion.
    const Graph graph{{{{1, 0.75, 0}, {5, 0.75, 1}}, {{2, 0.75, 2}},
                       {{3, 0.75, 3}}, {{4, 0.75, 4}},
                       {{6, 0.75, 6}, {8, 0.75, 8}}, {{4, 0.75, 5}},
                       {{7, 0.75, 7}}, {}, {{9, 0.75, 9}}, {{10, 0.75, 10}},
                       {{7, 0.75, 11}}},
                      {{0, 1}, {0, 0}, {1, 0}, {2, 0}, {2, 1}, {1, 1}, {3, 1},
                       {4, 1}, {2, 2}, {3, 2}, {4, 2}}};
    const GridMap grid(graph);
    const BatteryModel battery{};
    DqnRouter router(graph, battery, 0, true, false);
    router.load(file);
    Reservations bookings(11, 12);
    bookings.tracks[1].push_back({0, 2, otherVehicle});
    bookings.tracks[7].push_back({0, never, otherVehicle});
    const auto route = router.plan(graph, grid, bookings, 0, 7, 0, 100, 2, RoutePhase::Delivery, 0);
    require(route && route->size() == 7 && route->at(1).node == 5 &&
            route->at(2).node == 4 && route->back().departure == 102,
            "later but lower-motion label was discarded in the second search budget");
}

}  // namespace

int main() {
    try {
        const Checkpoint checkpoint;
        modelChecks(checkpoint.file);
        gridChecks();
        routerChecks(checkpoint.file);
        routerBoundaryChecks(checkpoint.file);
        routerBacktrackingChecks(checkpoint.file);
        verifyV3MovingDominance(checkpoint.file);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}

