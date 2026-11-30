#include "dqn_route.hpp"

#include <chrono>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <map>
#include <optional>
#include <random>
#include <set>
#include <string>
#include <unordered_set>
#include <utility>

namespace pv {
struct Settings {
    std::string mode;
    int cars;
    int batches;
    double speed;
    unsigned seed;
    double energy;
    BatteryModel battery;
    double horizon = 43200.0;
    double stall = 1500.0;
    double quiet = 3600.0;
    double sample = 1800.0;
    bool chain = false;
    std::string trace;
    std::string dump;
    std::string curve;
    std::string dqnModel;
    std::string dqnTraining;
    bool dqnImproved = true;
    double dqnTrafficWeight = 0.0;
    TrafficPolicy traffic;
    std::string trafficCsv;
    TurnPolicy turns;
    bool turnStats = false;
    double replanInterval = 0.0;
    bool chargeTrafficPriority = false;
};

enum class Reason { None, Pickup, Delivery, Return, Energy, Battery, Metering };

struct Trip {
    Task task;
    Path path;
    double dispatched, picked, delivered, returned;
    bool hasPicked = false;
    bool hasDelivered = false;
};

struct Vehicle {
    int park;
    Graph graph;
    std::vector<double> distanceFromPark;
    std::optional<Trip> active;
    BatteryState battery;
    std::optional<GridMap> grid;
};

struct Metrics {
    int refusals = 0;
    int stalls = 0;
    int conflicts = 0;
    int deadlocks = 0;
    int idleStalls = 0;
    int refusedStalls = 0;
    int quietEvents = 0;
    int unassignedRounds = 0;
    int chained = 0;
    int chainRefusals = 0;
    int refusalPickup = 0;
    int refusalDelivery = 0;
    int refusalReturn = 0;
    int refusalEnergy = 0;
    int batteryPrescreen = 0;
    int batteryPlanRefusals = 0;
    int chargeStarts = 0;
    int chargeCompletions = 0;
    int chargingAtEnd = 0;
    double chargingTime = 0.0;
    double finalWhMin = 0.0;
    double finalWhMax = 0.0;
    double finalWhSum = 0.0;
    double moving = 0.0;
    double emptyMoving = 0.0;
    double waiting = 0.0;
    double tardy = 0.0;
};

class Simulation {
public:
    Simulation(Layout layout, Settings settings)
        : layout_(std::move(layout)), settings_(std::move(settings)),
          production_(layout_, settings_.batches, settings_.mode != "b"),
          reservations_(int(layout_.graph.adj.size()), layout_.tracks) {
        if (settings_.cars > int(layout_.parking.size())) throw std::invalid_argument("too many vehicles");
        if (!settings_.dqnModel.empty() || !settings_.dqnTraining.empty()) {
            dqn_.emplace(layout_.graph, settings_.battery, settings_.seed, settings_.dqnImproved,
                         !settings_.dqnTraining.empty(), settings_.dqnTrafficWeight);
            if (!settings_.dqnModel.empty()) dqn_->load(settings_.dqnModel);
        }
        const auto n = layout_.graph.adj.size();
        lengths_.resize(n, std::vector<double>(n, never));
        for (int goal = 0; goal < int(n); ++goal) {
            const auto toGoal = routing_detail::distancesTo(layout_.graph, goal);
            for (int start = 0; start < int(n); ++start) lengths_[start][goal] = toGoal[start];
        }
        auto parking = layout_.parking;
        std::mt19937 rng(settings_.seed);
        std::shuffle(parking.begin(), parking.end(), rng);
        for (int i = 0; i < settings_.cars; ++i) {
            Vehicle car{parking[i], layout_.graph, {}, {}, {settings_.battery.capacityWh}, {}};
            // Every vehicle has its own off-aisle spur. Idle vehicles therefore
            // occupy physical space without cutting through the common network.
            std::unordered_set<int> otherParking(parking.begin(), parking.end());
            otherParking.erase(car.park);
            for (auto& edges : car.graph.adj) {
                edges.erase(std::remove_if(edges.begin(), edges.end(), [&](const Edge& e) {
                    return otherParking.count(e.to) != 0;
                }), edges.end());
            }
            car.distanceFromPark = lengths_[car.park];
            if (dqn_) car.grid.emplace(car.graph);
            vehicles_.push_back(std::move(car));
        }
        if (!settings_.trafficCsv.empty()) {
            trafficCsv_.open(settings_.trafficCsv);
            if (!trafficCsv_) throw std::runtime_error("cannot open traffic CSV");
            trafficCsv_ << "track,begin_s,end_s,wait_s\n" << std::fixed << std::setprecision(6);
        }
        if (!settings_.trace.empty()) {
            trace_.open(settings_.trace);
            trace_ << "time,vehicle,event,kind,from,to,batch,note\n";
        }
        if (!settings_.dump.empty()) {
            dump_.open(settings_.dump);
        }
        if (!settings_.curve.empty()) {
            curve_.open(settings_.curve);
            curve_ << "time_s,finished,deliveries,diffusion_finished,moving_s,waiting_s,"
                      "empty_moving_s,diffusion_starved_s,diffusion_blocked_s,busy_vehicles\n";
        }
    }

    bool run() {
        double lastDelivery = 0.0;
        double lastProduct = 0.0;
        double nextDispatch = 0.0;
        double nextReplan = settings_.replanInterval > 0 ? settings_.replanInterval : never;
        verifyMaterial();
        while (true) {
            production_.finishProcessing(now_);
            const bool chargeCompleted = executeArrivals();
            if (production_.finished == settings_.batches || now_ >= settings_.horizon) break;
            production_.startProcessing(now_);
            markProgress();
            if (production_.deliveries != deliveredCount_) {
                deliveredCount_ = production_.deliveries;
                lastDelivery = now_;
                verifyMaterial();
            }
            if (production_.finished != finishedCount_) {
                finishedCount_ = production_.finished;
                lastProduct = now_;
            }
            if (now_ + epsilon >= nextReplan) {
                replanActiveTrips();
                nextReplan = now_ + settings_.replanInterval;
            }
            if (chargeCompleted || now_ + epsilon >= nextDispatch) {
                dispatch();
                nextDispatch = now_ + 2.0;
            }
            // A long interval with no dispatch, no delivery and no completion is
            // the terminal signature of a stuck run. It is classified below; the
            // 1500 s condition itself is kept for comparability with earlier data.
            if (now_ - lastDelivery > settings_.stall && !hasActive() && !hasCharging()
                && now_ - lastProduct > settings_.stall) {
                ++metrics_.stalls;
                classifyStall(lastDelivery, lastProduct);
                break;
            }
            if (now_ - lastDelivery > settings_.quiet && now_ - lastProduct > settings_.quiet
                && !quiet_.count(int(now_ / settings_.quiet))) {
                quiet_.insert(int(now_ / settings_.quiet));
                ++metrics_.quietEvents;
                event("long_quiet", -1, "", "", 0, "no delivery or completion for the threshold");
            }
            double next = std::min({settings_.horizon, nextDispatch, nextReplan});
            for (const auto& m : production_.machines) next = std::min(next, m.finish);
            for (const auto& car : vehicles_) {
                next = std::min(next, car.battery.chargeEnd);
                if (!car.active) continue;
                const auto& trip = *car.active;
                if (!trip.hasPicked) next = std::min(next, trip.picked);
                if (!trip.hasDelivered) next = std::min(next, trip.delivered);
                next = std::min(next, trip.returned);
            }
            if (next <= now_) throw std::logic_error("simulation clock stopped");
            production_.account(next - now_);
            now_ = next;
            sampleCurve();
        }
        sampleCurve();
        for (const auto& car : vehicles_) if (car.active) accountTrip(*car.active, now_);
        if (curve_) curve_.close();
        verifyMaterial();
        verifyBookings();
        if (trafficCsv_.is_open()) {
            trafficCsv_.close();
            if (!trafficCsv_) throw std::runtime_error("failed to write traffic CSV");
        }
        reportBatteries();
        if (settings_.replanInterval > 0) {
            std::cerr << "rolling_replan attempts=" << replanAttempts_
                      << " commits=" << replanCommits_
                      << " priority_attempts=" << priorityAttempts_
                      << " priority_commits=" << priorityCommits_
                      << " priority_yields=" << priorityYields_ << '\n';
        }
        if (settings_.turnStats) {
            std::cerr << "turn_stats calls=" << turnPlanCalls_
                      << " expanded=" << turnSearchStats_.expanded
                      << " planner_ms=" << std::fixed << std::setprecision(3) << turnPlannerMs_
                      << " turns=" << executedTurns_ << " turn_seconds=" << executedTurnSeconds_ << '\n';
        }
        if (dqn_) {
            std::cerr << "DQN route calls=" << dqn_->calls() << " failures=" << dqn_->failures()
                      << " budget_failures=" << dqn_->budgetFailures()
                      << " transitions=" << dqn_->samples() << " updates=" << dqn_->updates()
                      << " loss=" << dqn_->loss() << '\n';
            if (!settings_.dqnTraining.empty() && metrics_.conflicts == 0) {
                if (dqn_->updates() > 0) dqn_->save(settings_.dqnTraining);
                else std::cerr << "DQN checkpoint not written: no optimizer updates\n";
            }
        }
        const int unfinished = settings_.batches - production_.finished;
        std::cout << std::fixed << std::setprecision(4)
                  << settings_.mode << ',' << settings_.cars << ',' << settings_.batches << ','
                  << settings_.speed << ',' << settings_.seed << ',' << int(unfinished == 0) << ','
                  << now_ << ',' << production_.finished << ','
                  << (now_ > 0 ? production_.finished * 3600.0 / now_ : 0.0) << ','
                  << production_.starved << ',' << production_.blocked << ',' << production_.both << ','
                  << metrics_.moving << ',' << metrics_.waiting << ',' << metrics_.tardy << ','
                  << metrics_.refusals << ',' << metrics_.stalls << ',' << metrics_.conflicts << ','
                  << production_.deliveries << ',' << production_.trayReturns << ','
                  << metrics_.emptyMoving << ','
                  // Diagnostics appended after the original 21 columns.
                  << unfinished << ','
                  << production_.candidates(now_).size() << ','
                  << metrics_.refusalPickup << ',' << metrics_.refusalDelivery << ','
                  << metrics_.refusalReturn << ',' << metrics_.refusalEnergy << ','
                  << metrics_.deadlocks << ',' << metrics_.idleStalls << ','
                  << metrics_.refusedStalls << ',' << metrics_.quietEvents << ','
                  << metrics_.unassignedRounds << ','
                  << t10_ << ',' << t90_ << ','
                  << (t90_ > t10_ ? 0.8 * settings_.batches * 3600.0 / (t90_ - t10_) : 0.0) << ','
                  << int(hasActive()) << ','
                  << metrics_.chained << ',' << metrics_.chainRefusals << ','
                  << metrics_.chargeStarts << ',' << metrics_.chargeCompletions << ','
                  << metrics_.chargingTime << ',' << metrics_.chargingAtEnd << ','
                  << metrics_.finalWhMin << ',' << metrics_.finalWhSum << ','
                  << metrics_.batteryPrescreen << ',' << metrics_.batteryPlanRefusals << '\n';
        if (dump_) {
            dump_ << std::fixed << std::setprecision(3);
            dump_ << "# backlog at end: unfinished=" << unfinished
                  << " issued=" << production_.issued
                  << " finished=" << production_.finished
                  << " pending_tasks=" << production_.candidates(now_).size()
                  << " time=" << now_ << '\n';
            dump_.close();
        }
        event("run_end", -1, "", "", 0, "complete=" + std::to_string(int(unfinished == 0)));
        // Exit 0 means the run is valid: no reservation conflict, no stuck state,
        // and either all batches finished or the observation window ended first.
        const bool truncated = now_ + epsilon >= settings_.horizon;
        return metrics_.conflicts == 0 && metrics_.stalls == 0 && (unfinished == 0 || truncated);
    }

private:
    Layout layout_;
    Settings settings_;
    std::optional<DqnRouter> dqn_;
    Production production_;
    Reservations reservations_;
    std::vector<Vehicle> vehicles_;
    std::vector<std::vector<double>> lengths_;
    // Counters are updated from const helpers for diagnosis only; they never
    // influence planning decisions.
    mutable Metrics metrics_;
    SearchStats turnSearchStats_;
    std::size_t turnPlanCalls_ = 0;
    double turnPlannerMs_ = 0;
    std::size_t executedTurns_ = 0;
    double executedTurnSeconds_ = 0;
    std::size_t replanAttempts_ = 0;
    std::size_t replanCommits_ = 0;
    std::size_t priorityAttempts_ = 0;
    std::size_t priorityCommits_ = 0;
    std::size_t priorityYields_ = 0;
    double now_ = 0.0;
    int deliveredCount_ = 0;
    int finishedCount_ = 0;
    double t10_ = 0.0;
    double t90_ = 0.0;
    bool t10Done_ = false;
    bool t90Done_ = false;
    std::set<int> quiet_;
    std::ofstream trace_;
    std::ofstream trafficCsv_;
    std::ofstream dump_;
    std::ofstream curve_;
    double nextSample_ = 0.0;

    void sampleCurve() {
        if (!curve_) return;
        while (now_ + epsilon >= nextSample_) {
            const int busy = int(std::count_if(vehicles_.begin(), vehicles_.end(),
                [](const Vehicle& car) { return car.active.has_value(); }));
            curve_ << std::fixed << std::setprecision(3) << nextSample_ << ','
                   << production_.finished << ',' << production_.deliveries << ','
                   << production_.bottleneckFinished << ','
                   << metrics_.moving << ',' << metrics_.waiting << ','
                   << metrics_.emptyMoving << ','
                   << production_.starved << ',' << production_.blocked << ','
                   << busy << '\n';
            nextSample_ += settings_.sample;
        }
    }

    void markProgress() {
        if (!t10Done_ && production_.finished >= settings_.batches / 10.0) {
            t10Done_ = true;
            t10_ = now_;
        }
        if (!t90Done_ && production_.finished >= 0.9 * settings_.batches) {
            t90Done_ = true;
            t90_ = now_;
        }
    }

    void event(const std::string& name, int vehicle, const std::string& from,
               const std::string& to, int batch, const std::string& note) {
        if (!trace_) return;
        trace_ << std::fixed << std::setprecision(3) << now_ << ',' << vehicle << ',' << name
               << ','
               << (batch == 0 ? "-" : std::to_string(batch)) << ',' << from << ',' << to << ','
               << batch << ',' << note << '\n';
    }

    bool hasActive() const {
        return std::any_of(vehicles_.begin(), vehicles_.end(), [](const Vehicle& car) {
            return car.active.has_value();
        });
    }

    bool hasCharging() const {
        return std::any_of(vehicles_.begin(), vehicles_.end(),
                           [](const Vehicle& car) { return car.battery.charging(); });
    }

    double tripEnergy(const Trip& trip, double begin, double end) const {
        return settings_.battery.planned(trip.path, trip.dispatched, trip.picked,
                                         trip.delivered, begin, end);
    }

    bool fitsBattery(const Vehicle& car, double required) const {
        return required <= car.battery.remainingWh - settings_.battery.reserve() + epsilon;
    }

    void settleBattery(Vehicle& car, const Trip& trip, double begin, double end) {
        if (!settings_.battery.enabled()) return;
        car.battery.remainingWh -= tripEnergy(trip, begin, end);
        if (car.battery.remainingWh < settings_.battery.reserve() - epsilon) {
            throw std::logic_error("vehicle battery fell below reserve");
        }
    }

    void startCharge(std::size_t index, const char* reason) {
        auto& car = vehicles_[index];
        auto& battery = car.battery;
        if (!settings_.battery.enabled() || car.active || battery.charging()
            || now_ >= settings_.horizon || production_.finished == settings_.batches) return;
        const double missing = settings_.battery.capacityWh - battery.remainingWh;
        const double end = now_ + 3600.0 * missing / settings_.battery.chargeW;
        if (missing <= epsilon || end <= now_ + epsilon) return;
        battery.chargeStart = now_;
        battery.chargeEnd = end;
        ++metrics_.chargeStarts;
        event("charge_start", int(index), std::to_string(car.park), "", 0,
              std::string(reason) + " wh=" + std::to_string(battery.remainingWh));
    }

    void reportBatteries() {
        if (!settings_.battery.enabled()) return;
        bool first = true;
        for (std::size_t index = 0; index < vehicles_.size(); ++index) {
            const auto& car = vehicles_[index];
            double remaining = car.battery.remainingWh;
            if (car.active) {
                const auto& trip = *car.active;
                const double begin = trip.hasDelivered ? trip.delivered : trip.dispatched;
                remaining -= tripEnergy(trip, begin, now_);
            } else if (car.battery.charging()) {
                remaining = std::min(settings_.battery.capacityWh, remaining +
                    (now_ - car.battery.chargeStart) * settings_.battery.chargeW / 3600.0);
                ++metrics_.chargingAtEnd;
                // Charging that crosses the observation deadline only counts up
                // to the deadline.
                metrics_.chargingTime += now_ - car.battery.chargeStart;
            }
            remaining = std::clamp(remaining, 0.0, settings_.battery.capacityWh);
            if (first) {
                metrics_.finalWhMin = metrics_.finalWhMax = remaining;
                first = false;
            } else {
                metrics_.finalWhMin = std::min(metrics_.finalWhMin, remaining);
                metrics_.finalWhMax = std::max(metrics_.finalWhMax, remaining);
            }
            metrics_.finalWhSum += remaining;
            if (trace_) {
                event("battery_final", int(index), "", "", 0,
                      "wh=" + std::to_string(remaining));
            }
        }
    }

    bool executeArrivals() {
        bool chargeCompleted = false;
        for (std::size_t index = 0; index < vehicles_.size(); ++index) {
            auto& car = vehicles_[index];
            if (car.battery.charging() && car.battery.chargeEnd <= now_ + epsilon) {
                ++metrics_.chargeCompletions;
                metrics_.chargingTime += now_ - car.battery.chargeStart;
                car.battery.remainingWh = settings_.battery.capacityWh;
                car.battery.chargeEnd = never;
                chargeCompleted = true;
                event("charge_end", int(index), std::to_string(car.park), "", 0,
                      "wh=" + std::to_string(car.battery.remainingWh));
            }
            if (!car.active) continue;
            auto& trip = *car.active;
            if (!trip.hasPicked && trip.picked <= now_ + epsilon) {
                production_.pickup(trip.task, now_);
                trip.hasPicked = true;
                event("pickup", int(index), std::to_string(trip.task.from),
                      std::to_string(trip.task.to), trip.task.batch, "");
            }
            if (!trip.hasDelivered && trip.delivered <= now_ + epsilon) {
                settleBattery(car, trip, trip.dispatched, trip.delivered);
                production_.deliver(trip.task);
                metrics_.tardy += std::max(0.0, trip.delivered - trip.task.deadline);
                trip.hasDelivered = true;
                event("deliver", int(index), std::to_string(trip.task.from),
                      std::to_string(trip.task.to), trip.task.batch,
                      "lateness=" + std::to_string(trip.delivered - trip.task.deadline));
                // Optional return-trip dispatch: the vehicle is standing at the
                // delivery berth at exactly this instant, so a new trip can start
                // there instead of driving empty back to its own parking slot.
                if (settings_.chain && (!settings_.battery.enabled() ||
                    (now_ < settings_.horizon && production_.finished < settings_.batches))
                    && chainAttempt(index)) continue;
            }
            if (trip.returned <= now_ + epsilon) {
                settleBattery(car, trip, trip.delivered, trip.returned);
                accountTrip(trip, now_);
                const int destination = trip.task.to;
                car.active.reset();
                event("return", int(index), std::to_string(destination),
                      std::to_string(car.park), 0, "");
                if (car.battery.remainingWh <= settings_.battery.capacityWh * settings_.battery.chargeFraction) {
                    startCharge(index, "threshold");
                }
            }
        }
        return chargeCompleted;
    }

    void accountTrip(const Trip& trip, double until) {
        const auto elapsed = [&](double begin, double end) {
            return std::max(0.0, std::min(until, end) - begin);
        };
        double moving = 0.0;
        double turning = 0.0;
        for (std::size_t i = 1; i < trip.path.size(); ++i) {
            const auto& previous = trip.path[i - 1];
            const double begin = previous.departure;
            if (previous.turnSeconds > 0) {
                const double duration = elapsed(begin - previous.turnSeconds, begin);
                if (duration > 0) ++executedTurns_;
                turning += duration;
            }
            const double duration = elapsed(begin, trip.path[i].arrival);
            moving += duration;
            if (trafficCsv_ && duration > 0) {
                const double arrived = trip.path[i - 1].arrival;
                const auto serviceOverlap = [&](double finished) {
                    return std::max(0.0, std::min(begin, finished)
                        - std::max(arrived, finished - serviceTime));
                };
                const double waiting = std::max(0.0, begin - arrived
                    - serviceOverlap(trip.picked) - serviceOverlap(trip.delivered)
                    - routing_detail::clearance - previous.turnSeconds);
                trafficCsv_ << trip.path[i].incomingTrack << ',' << begin << ','
                            << begin + duration << ',' << waiting << '\n';
            }
            if (begin < trip.picked || begin >= trip.delivered) metrics_.emptyMoving += duration;
        }
        const double service = elapsed(trip.picked - serviceTime, trip.picked)
                             + elapsed(trip.delivered - serviceTime, trip.delivered);
        metrics_.moving += moving;
        executedTurnSeconds_ += turning;
        const double stationary = elapsed(trip.dispatched, trip.returned) - moving - service;
        metrics_.waiting += std::max(0.0, stationary - turning);
    }

    std::vector<int> eligible(const Task& task, bool countPrescreen = false) const {
        std::vector<int> result;
        for (int i = 0; i < int(vehicles_.size()); ++i) {
            const auto& car = vehicles_[i];
            if (car.active || car.battery.charging()) continue;
            const double estimate = car.distanceFromPark[task.pickup]
                + lengths_[task.pickup][task.delivery] + lengths_[task.delivery][car.park]
                + 2 * serviceTime;
            if (!std::isfinite(estimate) || estimate > settings_.energy) continue;
            if (settings_.battery.enabled()
                && !fitsBattery(car, minimumEnergy(car, car.park, task))) {
                if (countPrescreen) ++metrics_.batteryPrescreen;
                continue;
            }
            result.push_back(i);
        }
        std::stable_sort(result.begin(), result.end(), [&](int a, int b) {
            return vehicles_[a].distanceFromPark[task.pickup]
                 < vehicles_[b].distanceFromPark[task.pickup];
        });
        return result;
    }

    double minimumEnergy(const Vehicle& car, int from, const Task& task) const {
        return settings_.battery.energy(lengths_[from][task.pickup] + lengths_[task.delivery][car.park],
                                        lengths_[task.pickup][task.delivery], 2 * serviceTime, 0);
    }

    void dispatch() {
        const bool online = settings_.mode == "assign" || settings_.mode == "full";
        while (true) {
            std::vector<bool> batteryRefused(settings_.battery.enabled() ? vehicles_.size() : 0);
            auto candidates = production_.candidates(now_);
            for (auto& task : candidates) {
                if (!task.planned) task.deadline += lengths_[task.pickup][task.delivery];
            }
            if (online) {
                std::stable_sort(candidates.begin(), candidates.end(), [&](const Task& a, const Task& b) {
                    const bool onlyA = eligible(a).size() == 1;
                    const bool onlyB = eligible(b).size() == 1;
                    if (onlyA != onlyB) return onlyA;
                    return a.deadline < b.deadline;
                });
            }
            bool assigned = false;
            for (const auto& task : candidates) {
                for (int index : eligible(task, true)) {
                    auto& vehicle = vehicles_[index];
                    auto attempt = makeTrip(vehicle, task);
                    if (!attempt.trip) {
                        ++metrics_.refusals;
                        switch (attempt.reason) {
                            case Reason::Pickup: ++metrics_.refusalPickup; break;
                            case Reason::Delivery: ++metrics_.refusalDelivery; break;
                            case Reason::Return: ++metrics_.refusalReturn; break;
                            case Reason::Energy: ++metrics_.refusalEnergy; break;
                            case Reason::Battery:
                                ++metrics_.batteryPlanRefusals;
                                batteryRefused[index] = true;
                                break;
                            case Reason::Metering: break;
                            case Reason::None: break;
                        }
                        event("refusal", index, std::to_string(task.from),
                              std::to_string(task.to), task.batch,
                              "reason=" + std::to_string(int(attempt.reason)));
                        continue;
                    }
                    production_.reserve(task);
                    reservations_.add(attempt.trip->path, index);
                    vehicle.active = std::move(attempt.trip);
                    event("dispatch", index, std::to_string(task.from),
                          std::to_string(task.to), task.batch,
                          "planned=" + std::to_string(int(task.planned)));
                    assigned = true;
                    break;
                }
                if (assigned) break;
            }
            if (!assigned) {
                // A round is "unassigned" when work was offered and at least one
                // vehicle was idle but every plan attempt was refused.
                const bool idle = std::any_of(vehicles_.begin(), vehicles_.end(),
                    [](const Vehicle& car) { return !car.active; });
                if (idle && !candidates.empty()) ++metrics_.unassignedRounds;
                if (settings_.battery.enabled()) {
                    for (std::size_t index = 0; index < vehicles_.size(); ++index) {
                        const auto& car = vehicles_[index];
                        if (car.active || car.battery.charging()) continue;
                        bool canWork = false;
                        bool canWorkAfterCharge = false;
                        for (const auto& task : candidates) {
                            const double required = minimumEnergy(car, car.park, task);
                            canWork |= fitsBattery(car, required);
                            canWorkAfterCharge |= required <= settings_.battery.capacityWh
                                                            - settings_.battery.reserve() + epsilon;
                        }
                        if ((!canWork && canWorkAfterCharge) || batteryRefused[index]) {
                            startCharge(index, "insufficient_wh");
                        }
                    }
                }
                break;
            }
        }
    }

    static void append(Path& whole, const Path& leg) {
        if (whole.back().node != leg.front().node) throw std::logic_error("broken route");
        whole.back().departure = leg.front().departure;
        whole.back().turnSeconds = leg.front().turnSeconds;
        whole.insert(whole.end(), leg.begin() + 1, leg.end());
    }

    // Try to hand a fresh task to a vehicle that has just unloaded and is still
    // standing at the delivery berth. The pickup leg is planned while ignoring
    // the vehicle's own committed return leg; only after a feasible pickup is
    // found are the old bookings released, and the delivery and return legs are
    // then planned against the full reservation table (including the new pickup
    // leg), so a chained trip can never overlap itself or any other vehicle.
    double routeBudget(const Vehicle& car) const {
        return car.battery.remainingWh - settings_.battery.reserve();
    }

    double segmentEnergy(const Path& path, double start, double service, RoutePhase phase) const {
        if (!dqn_ || !settings_.battery.enabled()) return 0.0;
        double travel = 0.0;
        for (std::size_t i = 1; i < path.size(); ++i) {
            travel += path[i].arrival - path[i - 1].departure;
        }
        const double wait = std::max(0.0, path.back().departure - start - travel - service);
        const bool loaded = phase == RoutePhase::Delivery;
        return settings_.battery.energy(loaded ? 0.0 : travel, loaded ? travel : 0.0, service, wait);
    }

    std::optional<Path> planLeg(const Vehicle& car, int from, int goal, double now, double ready,
                                double service, RoutePhase phase, double usableWh,
                                int ignoreOwner = -1, double earliestEntry = 0.0,
                                int initialPrevious = -1, const Reservations* staged = nullptr) {
        const auto& book = staged ? *staged : reservations_;
        if (dqn_) {
            return dqn_->plan(car.graph, car.grid.value(), book, from, goal,
                              now, ready, service, phase, usableWh, ignoreOwner);
        }
        const auto search = [&] {
            return pv::plan(car.graph, book, from, goal, now, ready, service,
                            settings_.mode == "full", ignoreOwner, settings_.traffic, earliestEntry,
                            settings_.turns, initialPrevious,
                            settings_.turnStats ? &turnSearchStats_ : nullptr);
        };
        if (!settings_.turnStats) return search();
        const auto started = std::chrono::steady_clock::now();
        auto path = search();
        turnPlannerMs_ += std::chrono::duration<double, std::milli>(
            std::chrono::steady_clock::now() - started).count();
        ++turnPlanCalls_;
        return path;
    }

    double nextMeteredEntry(const Path& leg, double previousLimit = 0.0) const {
        if (settings_.traffic.entryTrack < 0) return previousLimit;
        for (std::size_t i = leg.size(); i > 1; --i) {
            if (leg[i - 1].incomingTrack == settings_.traffic.entryTrack) {
                return leg[i - 2].departure + settings_.traffic.entryHeadway;
            }
        }
        return previousLimit;
    }

    bool needsPriorityReturn(const Vehicle& car) const {
        if (!settings_.chargeTrafficPriority || !car.active || !car.active->hasDelivered) {
            return false;
        }
        const auto& trip = *car.active;
        const double remaining = car.battery.remainingWh
            - tripEnergy(trip, trip.delivered, now_);
        return remaining <= settings_.battery.capacityWh * settings_.battery.chargeFraction;
    }

    void replanActiveTrips() {
        // The committed prefix is protected identically for both passes.
        // Only the order of requests for new future reservations is different.
        if (settings_.chargeTrafficPriority) {
            for (std::size_t index = 0; index < vehicles_.size(); ++index) {
                if (needsPriorityReturn(vehicles_[index])) replanTrip(index, true);
            }
        }
        for (std::size_t index = 0; index < vehicles_.size(); ++index) {
            if (!needsPriorityReturn(vehicles_[index])) replanTrip(index, false);
        }
    }

    std::optional<std::size_t> mutableAnchor(const Vehicle& car) const {
        if (!car.active || now_ < car.active->path.front().arrival) return std::nullopt;
        const auto& current = *car.active;
        const auto anchor = std::upper_bound(current.path.begin(), current.path.end(), now_ + epsilon,
            [](double time, const Leg& point) { return time < point.arrival; });
        if (anchor == current.path.end() || anchor == current.path.begin()) return std::nullopt;

        // Replan after the next arrival. Until then, even a vehicle waiting to
        // depart keeps its original node occupancy and incoming/outgoing move.
        if ((!current.hasPicked && anchor->node == current.task.pickup) ||
            (current.hasPicked && !current.hasDelivered && anchor->node == current.task.delivery) ||
            anchor->node == car.park ||
            (!current.hasPicked && anchor->arrival >= current.picked - epsilon) ||
            (!current.hasDelivered && anchor->arrival >= current.delivered - epsilon)) return std::nullopt;
        return static_cast<std::size_t>(anchor - current.path.begin());
    }

    std::optional<Trip> planSuffix(const Vehicle& car, std::size_t anchorIndex,
                                   const Reservations& staged) {
        const auto& current = car.active.value();
        const auto anchor = std::next(current.path.begin(), static_cast<std::ptrdiff_t>(anchorIndex));
        Trip candidate{current.task, Path(current.path.begin(), std::next(anchor)),
                       current.dispatched, current.picked, current.delivered, current.returned,
                       current.hasPicked, current.hasDelivered};
        auto appendStage = [&](int goal, double ready, double service, RoutePhase phase) {
            const auto& at = candidate.path.back();
            const int previous = std::prev(candidate.path.end(), 2)->node;
            auto leg = planLeg(car, at.node, goal, at.departure, ready, service, phase,
                               routeBudget(car), -1, nextMeteredEntry(candidate.path),
                               previous, &staged);
            if (!leg) return false;
            append(candidate.path, *leg);
            return true;
        };

        // The anchor arrival remains exactly the same. Recompute its departure.
        candidate.path.back().departure = anchor->arrival;
        if (!candidate.hasPicked) {
            if (!appendStage(candidate.task.pickup, candidate.task.ready, serviceTime,
                             RoutePhase::Pickup)) return std::nullopt;
            candidate.picked = candidate.path.back().departure;
        }
        if (!candidate.hasDelivered) {
            if (!appendStage(candidate.task.delivery, candidate.task.accept, serviceTime,
                             RoutePhase::Delivery)) return std::nullopt;
            candidate.delivered = candidate.path.back().departure;
        }
        if (!appendStage(car.park, 0.0, 0.0, RoutePhase::Return)) return std::nullopt;
        candidate.returned = candidate.path.back().departure;

        if (candidate.returned - candidate.dispatched > settings_.energy) return std::nullopt;
        if (settings_.battery.enabled() && !fitsBattery(car, tripEnergy(candidate,
            candidate.hasDelivered ? candidate.delivered : candidate.dispatched,
            candidate.returned))) return std::nullopt;

        if (settings_.traffic.entryTrack >= 0) {
            double lastEntry = -never;
            for (std::size_t i = 1; i < candidate.path.size(); ++i) {
                if (candidate.path[i].incomingTrack != settings_.traffic.entryTrack) continue;
                const double entry = candidate.path[i - 1].departure;
                if (entry - lastEntry + epsilon < settings_.traffic.entryHeadway) return std::nullopt;
                lastEntry = entry;
            }
        }
        return candidate;
    }

    void commitReplan(std::size_t index, std::size_t anchorIndex, Trip candidate,
                      bool priority, const std::string& eventName = "replan_commit") {
        auto& car = vehicles_[index];
        const auto& anchor = candidate.path[anchorIndex];
        ++replanCommits_;
        if (priority) ++priorityCommits_;
        event(eventName, static_cast<int>(index), std::to_string(anchor.node),
              std::to_string(candidate.task.to), candidate.task.batch,
              "anchor_s=" + std::to_string(anchor.arrival)
              + " old_return_s=" + std::to_string(car.active.value().returned)
              + " new_return_s=" + std::to_string(candidate.returned)
              + " charge_priority=" + std::to_string(priority));
        car.active = std::move(candidate);
    }

    bool tryPriorityYield(std::size_t index, std::size_t anchorIndex) {
        const auto& priorityCar = vehicles_[index];
        const auto& current = priorityCar.active.value();
        std::unordered_set<std::size_t> tried;
        for (std::size_t i = anchorIndex + 1; i < current.path.size(); ++i) {
            const auto& before = current.path[i - 1];
            const auto& after = current.path[i];
            const double earliest = before.arrival + routing_detail::clearance + before.turnSeconds;
            if (before.departure <= earliest + epsilon) continue;
            const double moveSeconds = after.arrival - before.departure;
            for (const auto& booking : reservations_.tracks.at(after.incomingTrack)) {
                if (booking.owner < 0 || booking.owner == static_cast<int>(index) ||
                    booking.end <= earliest || booking.begin >= before.departure + moveSeconds) continue;
                const auto otherIndex = static_cast<std::size_t>(booking.owner);
                const auto& other = vehicles_.at(otherIndex);
                if (!other.active || !other.active->hasDelivered || needsPriorityReturn(other)) continue;
                const auto otherAnchor = mutableAnchor(other);
                if (!otherAnchor || booking.begin < other.active->path[*otherAnchor].arrival) continue;
                if (!tried.insert(otherIndex).second) continue;

                const double firstAt = current.path[anchorIndex].arrival;
                const double secondAt = other.active->path[*otherAnchor].arrival;
                const auto owner = static_cast<int>(index);
                Reservations staged = reservations_;
                staged.release(owner, firstAt);
                staged.release(booking.owner, secondAt);
                // Reserve the yielding vehicle's guaranteed arrival before
                // offering the free suffix to the priority vehicle.
                auto& anchorBookings = staged.nodes.at(other.active->path[*otherAnchor].node);
                anchorBookings.push_back({secondAt, secondAt + routing_detail::clearance, booking.owner});
                auto first = planSuffix(priorityCar, anchorIndex, staged);
                anchorBookings.pop_back();
                if (!first || first->returned >= current.returned - epsilon) continue;
                staged.addSuffix(first->path, owner, firstAt);
                auto second = planSuffix(other, *otherAnchor, staged);
                if (!second) continue;
                staged.addSuffix(second->path, booking.owner, secondAt);
                reservations_ = std::move(staged);
                ++priorityYields_;
                commitReplan(index, anchorIndex, std::move(*first), true);
                commitReplan(otherIndex, *otherAnchor, std::move(*second), false, "replan_yield");
                return true;
            }
        }
        return false;
    }

    void replanTrip(std::size_t index, bool priority) {
        const auto& car = vehicles_[index];
        const auto anchorIndex = mutableAnchor(car);
        if (!anchorIndex) return;
        const auto& current = car.active.value();
        ++replanAttempts_;
        if (priority) {
            ++priorityAttempts_;
            if (tryPriorityYield(index, *anchorIndex)) return;
        }
        const auto owner = static_cast<int>(index);
        const double anchorTime = current.path[*anchorIndex].arrival;
        Reservations staged = reservations_;
        staged.release(owner, anchorTime);
        auto candidate = planSuffix(car, *anchorIndex, staged);
        // Regular replan preserves every milestone and improves at least one.
        if (!candidate || candidate->picked > current.picked + epsilon ||
            candidate->delivered > current.delivered + epsilon ||
            candidate->returned > current.returned + epsilon ||
            (candidate->picked >= current.picked - epsilon &&
             candidate->delivered >= current.delivered - epsilon &&
             candidate->returned >= current.returned - epsilon)) return;
        staged.addSuffix(candidate->path, owner, anchorTime);
        reservations_ = std::move(staged);
        commitReplan(index, *anchorIndex, std::move(*candidate), priority);
    }

    bool chainAttempt(std::size_t index) {
        auto& car = vehicles_[index];
        if (!car.active || !car.active->hasDelivered) return false;
        const double start = car.active->delivered;
        if (now_ + epsilon < start) return false;
        const int from = car.active->task.delivery;
        const Trip previous = *car.active;

        auto candidates = production_.candidates(now_);
        for (auto& task : candidates) {
            if (!task.planned) task.deadline += lengths_[task.pickup][task.delivery];
        }
        const bool online = settings_.mode == "assign" || settings_.mode == "full";
        if (online) {
            std::stable_sort(candidates.begin(), candidates.end(), [&](const Task& a, const Task& b) {
                const bool onlyA = singleEligible(a);
                const bool onlyB = singleEligible(b);
                if (onlyA != onlyB) return onlyA;
                return a.deadline < b.deadline;
            });
        }
        // Only tasks whose pickup is much closer to this delivery berth than to
        // the vehicle's parking slot are worth a chain attempt. The static test
        // keeps every unload event cheap; a vehicle standing at a berth must not
        // burn planning time on tasks it would reach faster from its park.
        constexpr double benefitFloor = 4.0;
        int tried = 0;
        for (const auto& task : candidates) {
            const double benefit = lengths_[task.delivery][car.park]
                + lengths_[car.park][task.pickup] - lengths_[from][task.pickup];
            if (!std::isfinite(benefit) || benefit < benefitFloor) continue;
            if (settings_.battery.enabled() && !fitsBattery(car, minimumEnergy(car, from, task))) continue;
            if (++tried > 3) break;
            const auto rollback = [&]() {
                reservations_.release(int(index), -never);
                reservations_.add(previous.path, int(index));
            };
            const auto refuse = [&](Reason reason) {
                ++metrics_.refusals;
                ++metrics_.chainRefusals;
                event("refusal", int(index), std::to_string(task.from),
                      std::to_string(task.to), task.batch,
                      "chain_reason=" + std::to_string(int(reason)));
            };
            double usableWh = routeBudget(car);
            auto pickup = planLeg(car, from, task.pickup, start, task.ready, serviceTime,
                                  RoutePhase::Pickup, usableWh, int(index));
            if (!pickup) { refuse(Reason::Pickup); continue; }
            // The merged path leaves a clearance-sized "ghost" hold on the
            // delivery berth that ends shortly after `start`. Release every
            // remaining booking of this vehicle so the new pickup can claim the
            // berth exactly at `start`; other vehicles' bookings are untouched.
            reservations_.release(int(index), -never);
            reservations_.add(*pickup, int(index));
            const double picked = pickup->back().departure;
            usableWh -= segmentEnergy(*pickup, start, serviceTime, RoutePhase::Pickup);
            auto delivery = planLeg(car, task.pickup, task.delivery, picked, task.accept,
                                    serviceTime, RoutePhase::Delivery, usableWh);
            if (!delivery) { rollback(); refuse(Reason::Delivery); continue; }
            reservations_.add(*delivery, int(index));
            const double delivered = delivery->back().departure;
            usableWh -= segmentEnergy(*delivery, picked, serviceTime, RoutePhase::Delivery);
            auto returning = planLeg(car, task.delivery, car.park, delivered, delivered,
                                     0.0, RoutePhase::Return, usableWh);
            if (!returning) { rollback(); refuse(Reason::Return); continue; }
            const double returned = returning->back().departure;
            if (returned - start > settings_.energy) {
                rollback();
                refuse(Reason::Energy);
                continue;
            }
            reservations_.add(*returning, int(index));
            Path whole = std::move(*pickup);
            append(whole, *delivery);
            append(whole, *returning);
            if (settings_.battery.enabled() && !fitsBattery(car,
                settings_.battery.planned(whole, start, picked, delivered, start, returned))) {
                rollback();
                ++metrics_.batteryPlanRefusals;
                refuse(Reason::Battery);
                continue;
            }
            for (std::size_t i = 1; i < whole.size(); ++i) {
                const auto& prev = whole[i - 1];
                const auto& current = whole[i];
                const auto& edges = car.graph.adj.at(prev.node);
                if (prev.departure < prev.arrival || current.departure < current.arrival
                    || std::none_of(edges.begin(), edges.end(), [&](const Edge& edge) {
                        return edge.to == current.node && edge.track == current.incomingTrack
                            && std::abs(current.arrival - prev.departure - edge.seconds) < epsilon;
                    })) throw std::logic_error("chained route does not follow the map");
            }
            production_.reserve(task);
            accountTrip(previous, start);
            car.active = Trip{task, std::move(whole), start, picked, delivered, returned};
            ++metrics_.chained;
            event("chain", int(index), std::to_string(task.from), std::to_string(task.to),
                  task.batch, "from_delivery=" + std::to_string(from)
                  + " benefit=" + std::to_string(benefit));
            return true;
        }
        return false;
    }

    int singleEligible(const Task& task) const {
        return int(eligible(task).size()) == 1;
    }

    struct Attempt {
        std::optional<Trip> trip;
        Reason reason = Reason::None;
    };

    Attempt makeTrip(const Vehicle& car, const Task& task) {
        return makeTripFrom(car, car.park, now_, task);
    }

    Attempt makeTripFrom(const Vehicle& car, int from, double startTime, const Task& task) {
        // The three departure delays are retried in order; only when all of them
        // fail is the task refused.
        Reason first = Reason::None;
        for (const double delay : {0.0, 15.0, 45.0}) {
            const double start = startTime + delay;
            double usableWh = routeBudget(car);
            if (dqn_ && settings_.battery.enabled()) {
                usableWh -= settings_.battery.energy(0.0, 0.0, 0.0, delay);
            }
            auto pickup = planLeg(car, from, task.pickup, start, task.ready, serviceTime,
                                  RoutePhase::Pickup, usableWh);
            if (!pickup) {
                if (first == Reason::None) first = Reason::Pickup;
                continue;
            }
            const double picked = pickup->back().departure;
            usableWh -= segmentEnergy(*pickup, start, serviceTime, RoutePhase::Pickup);
            const double pickupLimit = nextMeteredEntry(*pickup);
            const int pickupPrevious = pickup->size() > 1 ? (*pickup)[pickup->size() - 2].node : -1;
            auto delivery = planLeg(car, task.pickup, task.delivery, picked, task.accept,
                                    serviceTime, RoutePhase::Delivery, usableWh, -1, pickupLimit,
                                    pickupPrevious);
            if (!delivery) {
                if (first == Reason::None) first = Reason::Delivery;
                continue;
            }
            const double delivered = delivery->back().departure;
            usableWh -= segmentEnergy(*delivery, picked, serviceTime, RoutePhase::Delivery);
            const int deliveryPrevious = delivery->size() > 1
                ? (*delivery)[delivery->size() - 2].node : pickupPrevious;
            auto returning = planLeg(car, task.delivery, car.park, delivered, delivered,
                                     0.0, RoutePhase::Return, usableWh, -1,
                                     nextMeteredEntry(*delivery, pickupLimit), deliveryPrevious);
            if (!returning) {
                if (first == Reason::None) first = Reason::Return;
                continue;
            }
            const double returned = returning->back().departure;
            if (returned - start > settings_.energy) {
                if (first == Reason::None) first = Reason::Energy;
                continue;
            }
            append(*pickup, *delivery);
            append(*pickup, *returning);
            if (settings_.traffic.entryTrack >= 0) {
                double previousEntry = -never;
                bool admits = true;
                for (std::size_t i = 1; i < pickup->size(); ++i) {
                    if ((*pickup)[i].incomingTrack != settings_.traffic.entryTrack) continue;
                    const double entry = (*pickup)[i - 1].departure;
                    if (entry - previousEntry + epsilon < settings_.traffic.entryHeadway) {
                        admits = false;
                        break;
                    }
                    previousEntry = entry;
                }
                if (!admits) {
                    if (first == Reason::None) first = Reason::Metering;
                    continue;
                }
            }
            if (settings_.battery.enabled() && !fitsBattery(car,
                settings_.battery.planned(*pickup, startTime, picked, delivered, startTime, returned))) {
                first = Reason::Battery;
                continue;
            }
            for (std::size_t i = 1; i < pickup->size(); ++i) {
                const auto& previous = (*pickup)[i - 1];
                const auto& current = (*pickup)[i];
                const auto& edges = car.graph.adj.at(previous.node);
                if (previous.departure < previous.arrival || current.departure < current.arrival
                    || std::none_of(edges.begin(), edges.end(), [&](const Edge& edge) {
                        return edge.to == current.node && edge.track == current.incomingTrack
                            && std::abs(current.arrival - previous.departure - edge.seconds) < epsilon;
                    })) throw std::logic_error("route does not follow the map or reservation times");
            }
            return {Trip{task, std::move(*pickup), startTime, picked, delivered, returned}, Reason::None};
        }
        return {std::nullopt, first};
    }

    void verifyMaterial() const {
        std::vector<int> batches;
        int trays = 0;
        for (const auto& car : vehicles_) {
            if (!car.active || car.active->hasDelivered) continue;
            const auto& trip = *car.active;
            if (trip.task.kind == Kind::Tray && trip.hasPicked) ++trays;
            if (trip.task.kind == Kind::Basket
                && (trip.hasPicked || trip.task.from == Production::warehouse)) {
                batches.push_back(trip.task.batch);
            }
        }
        production_.verify(batches, trays);
    }

    void verifyBookings() {
        auto check = [&](const std::vector<Booking>& list) {
            auto ordered = list;
            std::sort(ordered.begin(), ordered.end(), [](const Booking& a, const Booking& b) {
                return a.begin < b.begin;
            });
            double end = -never;
            for (const auto& b : ordered) {
                if (b.begin + epsilon < end) ++metrics_.conflicts;
                end = std::max(end, b.end);
            }
        };
        for (const auto& node : reservations_.nodes) check(node);
        for (const auto& track : reservations_.tracks) check(track);
        if (settings_.traffic.entryTrack >= 0) {
            std::vector<double> entries;
            for (const auto& booking : reservations_.tracks.at(settings_.traffic.entryTrack)) {
                entries.push_back(booking.begin);
            }
            std::sort(entries.begin(), entries.end());
            for (std::size_t i = 1; i < entries.size(); ++i) {
                if (entries[i] - entries[i - 1] + epsilon < settings_.traffic.entryHeadway) {
                    throw std::logic_error("metered track headway violated");
                }
            }
        }
    }

    // Wait-for graph among active vehicles. An edge u -> v means u's next
    // committed movement overlaps a reservation owned by v. With strictly
    // non-overlapping hard bookings the graph must stay acyclic; a cycle is a
    // genuine inconsistency worth dumping rather than a modelling choice.
    std::vector<std::vector<int>> waitFor(size_t& edgeCount) const {
        std::vector<std::vector<int>> edges(vehicles_.size());
        edgeCount = 0;
        for (std::size_t u = 0; u < vehicles_.size(); ++u) {
            const auto& car = vehicles_[u];
            if (!car.active) continue;
            const auto& path = car.active->path;
            std::size_t next = 0;
            while (next + 1 < path.size() && path[next].arrival <= now_) ++next;
            if (next + 1 >= path.size()) continue;
            const double begin = std::max(now_, path[next].departure);
            const double end = path[next].arrival;
            if (end <= begin) continue;
            std::set<int> seen;
            auto probe = [&](const std::vector<Booking>& list) {
                for (const auto& booking : list) {
                    if (booking.owner < 0 || booking.owner == int(u)) continue;
                    if (booking.begin < end && booking.end > begin) seen.insert(booking.owner);
                }
            };
            probe(reservations_.nodes.at(path[next].node));
            if (path[next].incomingTrack >= 0) {
                probe(reservations_.tracks.at(path[next].incomingTrack));
            }
            for (const int v : seen) {
                edges[u].push_back(v);
                ++edgeCount;
            }
        }
        return edges;
    }

    int countCycles(const std::vector<std::vector<int>>& edges) const {
        const std::size_t n = edges.size();
        std::vector<int> color(n, 0);
        int cycles = 0;
        std::function<void(int, int)> visit = [&](int node, int parent) {
            color[node] = 1;
            for (const int next : edges[node]) {
                if (color[next] == 0) {
                    visit(next, node);
                } else if (color[next] == 1 && next != parent) {
                    ++cycles;
                }
            }
            color[node] = 2;
        };
        for (std::size_t i = 0; i < n; ++i) if (color[i] == 0) visit(int(i), -1);
        return cycles;
    }

    void classifyStall(double lastDelivery, double lastProduct) {
        size_t edgeCount = 0;
        const auto edges = waitFor(edgeCount);
        const int cycles = countCycles(edges);
        const auto pending = production_.candidates(now_);
        const bool anyEligible = std::any_of(pending.begin(), pending.end(), [&](const Task& task) {
            return !eligible(task).empty();
        });
        const bool insufficientBattery = settings_.battery.enabled() && !pending.empty()
            && std::none_of(pending.begin(), pending.end(), [&](const Task& task) {
                return std::any_of(vehicles_.begin(), vehicles_.end(), [&](const Vehicle& car) {
                    return fitsBattery(car, minimumEnergy(car, car.park, task));
                });
            });
        std::string kind = "idle_no_work";
        if (cycles > 0) {
            kind = "wait_for_cycle";
            ++metrics_.deadlocks;
        } else if (!pending.empty() && anyEligible) {
            kind = "all_plans_refused";
            ++metrics_.refusedStalls;
        } else {
            if (insufficientBattery) kind = "battery_infeasible";
            ++metrics_.idleStalls;
        }
        std::cerr << "stall time=" << now_ << " finished=" << production_.finished
                  << " issued=" << production_.issued << " candidates=" << pending.size()
                  << " kind=" << kind << " wait_edges=" << edgeCount << '\n';
        event("stall", -1, "", "", 0, "kind=" + kind + " lastDelivery="
              + std::to_string(lastDelivery) + " lastProduct=" + std::to_string(lastProduct));
        writeDump(kind, edges, pending);
    }

    void writeDump(const std::string& kind, const std::vector<std::vector<int>>& edges,
                   const std::vector<Task>& pending) {
        if (!dump_) return;
        dump_ << std::fixed << std::setprecision(3);
        dump_ << "=== " << kind << " at time " << now_ << " mode=" << settings_.mode
              << " cars=" << settings_.cars << " seed=" << settings_.seed
              << " batches=" << settings_.batches << " finished=" << production_.finished
              << " issued=" << production_.issued << '\n';
        for (std::size_t i = 0; i < vehicles_.size(); ++i) {
            dump_ << "vehicle " << i << " park=" << vehicles_[i].park
                  << " active=" << int(vehicles_[i].active.has_value());
            if (vehicles_[i].active) {
                const auto& trip = *vehicles_[i].active;
                dump_ << " task=" << trip.task.from << "->" << trip.task.to
                      << " batch=" << trip.task.batch
                      << " picked=" << int(trip.hasPicked) << " delivered=" << int(trip.hasDelivered)
                      << " legs=" << trip.path.size();
            }
            dump_ << " waits_for=[";
            for (std::size_t k = 0; k < edges[i].size(); ++k) {
                dump_ << (k ? "," : "") << edges[i][k];
            }
            dump_ << "]\n";
        }
        for (const auto& task : pending) {
            dump_ << "task kind=" << int(task.kind) << " " << task.from << "->" << task.to
                  << " batch=" << task.batch << " priority=" << task.priority
                  << " deadline=" << task.deadline << " ready=" << task.ready
                  << " accept=" << task.accept << " planned=" << int(task.planned) << '\n';
        }
        for (std::size_t i = 0; i < production_.machines.size(); ++i) {
            const auto& m = production_.machines[i];
            dump_ << "machine " << i << " line=" << m.spec.line << " stage=" << m.spec.stage
                  << " input=" << m.input << " processing=" << m.processing
                  << " output=" << m.output.size() << " empty=" << m.empty
                  << " trays_in=" << m.traysIn << " trays_out=" << m.traysOut
                  << " in_reserved=" << int(m.inputReserved)
                  << " out_reserved=" << int(m.outputReserved)
                  << " next_feed=" << m.nextFeed << '\n';
        }
        const double until = now_ + 900.0;
        for (std::size_t node = 0; node < reservations_.nodes.size(); ++node) {
            for (const auto& booking : reservations_.nodes[node]) {
                if (booking.end <= now_ || booking.begin >= until) continue;
                dump_ << "node_booking node=" << node << " [" << booking.begin << ","
                      << booking.end << ") owner=" << booking.owner << '\n';
            }
        }
        for (std::size_t track = 0; track < reservations_.tracks.size(); ++track) {
            for (const auto& booking : reservations_.tracks[track]) {
                if (booking.end <= now_ || booking.begin >= until) continue;
                dump_ << "track_booking track=" << track << " [" << booking.begin << ","
                      << booking.end << ") owner=" << booking.owner << '\n';
            }
        }
        dump_.flush();
    }
};

// Static consistency report for a layout file. It uses the same parser as the
// simulation so map and code cannot silently disagree.
inline void checkLayout(const Layout& layout) {
    const auto& graph = layout.graph;
    std::cout << std::fixed << std::setprecision(2);
    std::cout << "nodes " << graph.adj.size() << '\n';
    std::cout << "tracks " << layout.tracks << '\n';
    std::cout << "machines " << layout.machines.size() << '\n';
    std::cout << "parking " << layout.parking.size() << '\n';
    std::cout << "raw " << layout.raw << " finished " << layout.finished << '\n';

    std::map<std::pair<int, int>, int> perLineStage;
    std::map<int, int> perLine;
    std::map<int, int> perStage;
    std::map<std::pair<int, double>, int> perLineStageTime;
    for (const auto& m : layout.machines) {
        ++perLineStage[{m.line, m.stage}];
        ++perLine[m.line];
        ++perStage[m.stage];
        ++perLineStageTime[{m.line, m.processing}];
    }
    for (const auto& [line, count] : perLine) {
        std::cout << "line " << line << " machines " << count << '\n';
    }
    for (const auto& [stage, count] : perStage) {
        std::cout << "stage " << stage << " machines " << count << '\n';
    }
    for (const auto& [key, count] : perLineStage) {
        std::cout << "line_stage " << key.first << " " << key.second << " count " << count << '\n';
    }
    for (const auto& [key, count] : perLineStageTime) {
        std::cout << "line_stage_time " << key.first << " " << key.second
                  << " nominal " << count << '\n';
    }

    // Machine endpoints must be distinct and be leaves of the road graph.
    std::set<int> endpoints{layout.raw, layout.finished};
    for (const auto& m : layout.machines) {
        if (!endpoints.insert(m.input).second) {
            std::cout << "ERROR duplicate machine input node " << m.input << '\n';
        }
        if (!endpoints.insert(m.output).second) {
            std::cout << "ERROR duplicate machine output node " << m.output << '\n';
        }
    }
    for (const int park : layout.parking) {
        if (!endpoints.insert(park).second) {
            std::cout << "ERROR parking node shares an endpoint " << park << '\n';
        }
    }
    std::set<int> parkingSet(layout.parking.begin(), layout.parking.end());
    std::cout << "parking_unique " << (parkingSet.size() == layout.parking.size() ? 1 : 0) << '\n';

    // Every location must keep its own approach spur: a machine接口 or parking
    // slot must have exactly one adjacent road node so it is a private berth.
    auto degree = [&](int node) {
        std::set<int> neighbours;
        for (const auto& edge : graph.adj[node]) neighbours.insert(edge.to);
        for (std::size_t from = 0; from < graph.adj.size(); ++from) {
            for (const auto& edge : graph.adj[from]) {
                if (edge.to == node) neighbours.insert(int(from));
            }
        }
        return int(neighbours.size());
    };
    int sharedParking = 0;
    for (const int park : layout.parking) {
        if (degree(park) != 1) ++sharedParking;
    }
    std::cout << "parking_not_private " << sharedParking << '\n';
    int sharedMachines = 0;
    for (const auto& m : layout.machines) {
        if (degree(m.input) != 1) ++sharedMachines;
        if (degree(m.output) != 1) ++sharedMachines;
    }
    std::cout << "machine_berth_not_private " << sharedMachines << '\n';

    // Physical segments used in both directions: both directions must map to the
    // same track id, which is what makes the single-width track share capacity.
    std::map<std::pair<int, int>, int> physical;
    std::map<std::pair<int, int>, int> reverseSameTrack;
    std::size_t directedTotal = 0;
    for (std::size_t from = 0; from < graph.adj.size(); ++from) {
        for (const auto& edge : graph.adj[from]) {
            ++directedTotal;
            const std::pair<int, int> key{std::min(int(from), edge.to), std::max(int(from), edge.to)};
            physical.emplace(key, edge.track);
            for (const auto& back : graph.adj[edge.to]) {
                if (back.to == int(from)) {
                    reverseSameTrack[key] = (back.track == edge.track) ? 1 : 0;
                }
            }
        }
    }
    std::size_t twoWaySegments = 0;
    std::size_t twoWayShared = 0;
    for (const auto& [key, flag] : reverseSameTrack) {
        ++twoWaySegments;
        twoWayShared += flag;
    }
    std::cout << "directed_edges " << directedTotal << '\n';
    std::cout << "physical_tracks " << physical.size() << '\n';
    std::cout << "two_way_segments " << twoWaySegments << '\n';
    std::cout << "two_way_shared_capacity " << twoWayShared << '\n';
    std::cout << "counterexamples " << (twoWaySegments - twoWayShared) << '\n';

    // Direction profile of every corridor, derived from node coordinates.
    auto hasEdge = [&](int from, int to) {
        return std::any_of(graph.adj[from].begin(), graph.adj[from].end(),
                           [&](const Edge& edge) { return edge.to == to; });
    };
    std::map<int, int> nextId;
    std::map<std::pair<int, int>, int> coordinateNode;
    for (std::size_t i = 0; i < graph.xy.size(); ++i) {
        coordinateNode[{int(std::lround(graph.xy[i].first)), int(std::lround(graph.xy[i].second))}] = int(i);
    }
    for (const int y : {4, 12, 20, 28}) {
        int east = 0, west = 0, both = 0;
        for (int x = 0; x < 34; ++x) {
            const auto a = coordinateNode.find({x, y});
            const auto b = coordinateNode.find({x + 1, y});
            if (a == coordinateNode.end() || b == coordinateNode.end()) continue;
            const bool f = hasEdge(a->second, b->second);
            const bool r = hasEdge(b->second, a->second);
            if (f && r) ++both;
            else if (f) ++east;
            else if (r) ++west;
        }
        std::cout << "row " << y << " east " << east << " west " << west
                  << " both " << both << '\n';
    }
    for (int x = 0; x <= 34; ++x) {
        int south = 0, north = 0, both = 0;
        for (int y = 4; y < 28; ++y) {
            const auto a = coordinateNode.find({x, y});
            const auto b = coordinateNode.find({x, y + 1});
            if (a == coordinateNode.end() || b == coordinateNode.end()) continue;
            const bool f = hasEdge(a->second, b->second);
            const bool r = hasEdge(b->second, a->second);
            if (f && r) ++both;
            else if (f) ++south;
            else if (r) ++north;
        }
        if (south + north + both > 0) {
            std::cout << "column " << x << " south " << south << " north " << north
                      << " both " << both << '\n';
        }
    }
    (void)nextId;

    // Machine接口 and parking berths must be reachable in both directions.
    auto reach = [&](bool backwards) {
        std::vector<std::vector<int>> reverse(graph.adj.size());
        for (std::size_t from = 0; from < graph.adj.size(); ++from) {
            for (const auto& edge : graph.adj[from]) reverse[edge.to].push_back(int(from));
        }
        std::vector<char> seen(graph.adj.size(), 0);
        std::vector<int> stack{layout.raw};
        seen[layout.raw] = 1;
        while (!stack.empty()) {
            const int current = stack.back();
            stack.pop_back();
            if (backwards) {
                for (const int next : reverse[current]) if (!seen[next]) { seen[next] = 1; stack.push_back(next); }
            } else {
                for (const auto& edge : graph.adj[current]) if (!seen[edge.to]) { seen[edge.to] = 1; stack.push_back(edge.to); }
            }
        }
        int missing = 0;
        for (const auto& m : layout.machines) {
            missing += (seen[m.input] ? 0 : 1) + (seen[m.output] ? 0 : 1);
        }
        for (const int park : layout.parking) missing += seen[park] ? 0 : 1;
        return missing;
    };
    std::cout << "unreachable_forward " << reach(false) << '\n';
    std::cout << "unreachable_backward " << reach(true) << '\n';

    // Cross-line dispatch needs every line's berths on one connected component.
    std::vector<int> component(graph.adj.size(), -1);
    int components = 0;
    for (std::size_t start = 0; start < graph.adj.size(); ++start) {
        if (component[start] >= 0) continue;
        std::vector<int> stack{int(start)};
        component[start] = components;
        while (!stack.empty()) {
            const int current = stack.back();
            stack.pop_back();
            for (const auto& edge : graph.adj[current]) {
                if (component[edge.to] < 0) {
                    component[edge.to] = components;
                    stack.push_back(edge.to);
                }
            }
            for (std::size_t from = 0; from < graph.adj.size(); ++from) {
                for (const auto& edge : graph.adj[from]) {
                    if (edge.to == current && component[int(from)] < 0) {
                        component[int(from)] = components;
                        stack.push_back(int(from));
                    }
                }
            }
        }
        ++components;
    }
    std::cout << "weak_components " << components << '\n';
}
}

int main(int argc, char** argv) {
    if (argc < 3) {
        std::cerr << "usage: pv_agv layout.txt {check|grid|b|a|assign|full} [vehicles batches speed seed"
                     " [max_trip_seconds]] [--horizon=S] [--stall=S] [--quiet=S] [--trace=FILE] [--dump=FILE]\n"
                     "battery: --battery-wh=Wh [--empty-w=W] [--loaded-w=W] [--service-w=W]"
                     " [--wait-w=W] [--charge-w=W] [--battery-reserve=R] [--battery-charge-at=R]\n"
                     "routing: --dqn=WEIGHTS [--dqn-traffic-weight=W] | "
                     "--dqn-train=NEW_WEIGHTS [--dqn-variant=improved|vanilla]\n"
                     "turn study: --turn-90-s=S [--turn-heuristic] [--turn-stats]\n"
                     "rolling replan: --replan-interval=S [--charge-traffic-priority]\n";
        return 2;
    }
    try {
        std::string mode = argv[2];
        if (mode == "check") {
            pv::checkLayout(pv::loadLayout(argv[1], 0.8));
            return 0;
        }
        if (mode == "grid") {
            const auto layout = pv::loadLayout(argv[1], 0.8);
            pv::GridMap(layout.graph).writeCsv(std::cout, &layout);
            return 0;
        }
        std::vector<std::string> positional;
        std::vector<std::string> options;
        for (int i = 3; i < argc; ++i) {
            const std::string arg = argv[i];
            if (arg.rfind("--", 0) == 0) options.push_back(arg);
            else positional.push_back(arg);
        }
        if (positional.size() < 4 || positional.size() > 5) {
            throw std::invalid_argument("invalid scenario parameters");
        }
        pv::Settings settings{};
        settings.mode = mode;
        settings.cars = std::stoi(positional[0]);
        settings.batches = std::stoi(positional[1]);
        settings.speed = std::stod(positional[2]);
        settings.seed = static_cast<unsigned>(std::stoul(positional[3]));
        settings.energy = positional.size() == 5 ? std::stod(positional[4]) : pv::never;
        bool variantSpecified = false;
        for (const auto& option : options) {
            const auto split = option.find('=');
            const std::string key = option.substr(0, split);
            const std::string value = split == std::string::npos ? "" : option.substr(split + 1);
            if (key == "--horizon") settings.horizon = std::stod(value);
            else if (key == "--stall") settings.stall = std::stod(value);
            else if (key == "--quiet") settings.quiet = std::stod(value);
            else if (key == "--sample") settings.sample = std::stod(value);
            else if (key == "--trace") settings.trace = value;
            else if (key == "--dump") settings.dump = value;
            else if (key == "--curve") settings.curve = value;
            else if (key == "--traffic-csv") settings.trafficCsv = value;
            else if (key == "--turn-90-s") {
                const double seconds = std::stod(value);
                if (!std::isfinite(seconds) || seconds <= 0) {
                    throw std::invalid_argument("--turn-90-s expects positive finite seconds");
                }
                settings.turns.secondsPerRadian = seconds / (pv::routing_detail::pi / 2);
            }
            else if (option == "--turn-heuristic") settings.turns.heuristic = true;
            else if (option == "--turn-stats") settings.turnStats = true;
            else if (key == "--replan-interval") {
                std::size_t used = 0;
                settings.replanInterval = std::stod(value, &used);
                if (used != value.size() || !std::isfinite(settings.replanInterval) ||
                    settings.replanInterval < pv::routing_detail::clearance) {
                    throw std::invalid_argument("--replan-interval expects seconds >= 0.1");
                }
            }
            else if (option == "--charge-traffic-priority") settings.chargeTrafficPriority = true;
            else if (key == "--congestion-weight") settings.traffic.weight = std::stod(value);
            else if (key == "--congestion-window") settings.traffic.window = std::stod(value);
            else if (key == "--entry-track") settings.traffic.entryTrack = std::stoi(value);
            else if (key == "--entry-headway") settings.traffic.entryHeadway = std::stod(value);
            else if (key == "--battery-wh") settings.battery.capacityWh = std::stod(value);
            else if (key == "--empty-w") settings.battery.emptyW = std::stod(value);
            else if (key == "--loaded-w") settings.battery.loadedW = std::stod(value);
            else if (key == "--service-w") settings.battery.serviceW = std::stod(value);
            else if (key == "--wait-w") settings.battery.waitW = std::stod(value);
            else if (key == "--charge-w") settings.battery.chargeW = std::stod(value);
            else if (key == "--battery-reserve") settings.battery.reserveFraction = std::stod(value);
            else if (key == "--battery-charge-at") settings.battery.chargeFraction = std::stod(value);
            else if (key == "--chain") settings.chain = value.empty() || value == "1" || value == "true";
            else if (key == "--dqn" || key == "--dqn-train") {
                if (value.empty()) throw std::invalid_argument(key + " requires a weights filename");
                if (key == "--dqn") settings.dqnModel = value;
                else settings.dqnTraining = value;
            } else if (key == "--dqn-variant") {
                if (value != "improved" && value != "vanilla") {
                    throw std::invalid_argument("DQN variant must be improved or vanilla");
                }
                variantSpecified = true;
                settings.dqnImproved = value == "improved";
            }
            else if (key == "--dqn-traffic-weight") settings.dqnTrafficWeight = std::stod(value);
            else throw std::invalid_argument("unknown option " + key);
        }
        if (!settings.dqnModel.empty() && !settings.dqnTraining.empty()) {
            throw std::invalid_argument("--dqn and --dqn-train are mutually exclusive");
        }
        if (variantSpecified && settings.dqnTraining.empty()) {
            throw std::invalid_argument("--dqn-variant requires --dqn-train");
        }
        if (settings.replanInterval > 0 &&
            (mode != "full" || !settings.dqnModel.empty() || !settings.dqnTraining.empty())) {
            throw std::invalid_argument("--replan-interval requires full A*");
        }
        if (settings.chargeTrafficPriority &&
            (settings.replanInterval == 0 || !settings.battery.enabled())) {
            throw std::invalid_argument("--charge-traffic-priority requires --replan-interval and --battery-wh");
        }
        if (!std::isfinite(settings.dqnTrafficWeight) || settings.dqnTrafficWeight < 0 ||
            (settings.dqnTrafficWeight > 0 && settings.dqnModel.empty())) {
            throw std::invalid_argument("a positive DQN traffic weight requires --dqn");
        }
        if (!settings.dqnTraining.empty() &&
            std::filesystem::exists(settings.dqnTraining)) {
            throw std::invalid_argument("DQN training needs a new checkpoint filename");
        }
        if ((settings.mode != "b" && settings.mode != "a" && settings.mode != "assign"
             && settings.mode != "full") || settings.cars < 1 || settings.batches < 1
            || settings.batches > 5000 || settings.speed <= 0 || !std::isfinite(settings.speed)
            || !(settings.energy > 0) || !settings.battery.valid() || settings.stall <= 0 || settings.quiet <= 0
            || settings.sample <= 0 || settings.horizon <= 0) throw std::invalid_argument("invalid scenario parameters");
        auto layout = pv::loadLayout(argv[1], settings.speed);
        if ((settings.turns.heuristic && settings.turns.secondsPerRadian <= 0) ||
            ((settings.turns.secondsPerRadian > 0 || settings.turnStats) &&
             (mode != "full" || settings.chain || !settings.dqnModel.empty() ||
              !settings.dqnTraining.empty()))) {
            throw std::invalid_argument("turn study requires full A* with no chain; heuristic requires --turn-90-s");
        }
        const auto& traffic = settings.traffic;
        if (!std::isfinite(traffic.weight) || traffic.weight < 0 ||
            !std::isfinite(traffic.window) || traffic.window <= 0 ||
            !std::isfinite(traffic.entryHeadway) || traffic.entryHeadway < 0 ||
            traffic.entryTrack < -1 || traffic.entryTrack >= layout.tracks ||
            ((traffic.entryTrack >= 0) != (traffic.entryHeadway > 0)) ||
            ((traffic.weight > 0 || traffic.entryTrack >= 0) &&
             (settings.mode != "full" || !settings.dqnModel.empty() || !settings.dqnTraining.empty())) ||
            (traffic.entryTrack >= 0 && settings.chain)) {
            throw std::invalid_argument("invalid traffic policy: use full A*; entry metering requires a valid track, positive headway and no chain");
        }
        pv::Simulation simulation(std::move(layout), settings);
        return simulation.run() ? 0 : 1;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
