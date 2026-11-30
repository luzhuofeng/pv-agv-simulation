#pragma once

#include "layout.hpp"

#include <algorithm>
#include <cmath>
#include <deque>
#include <limits>
#include <stdexcept>
#include <tuple>
#include <vector>

namespace pv {
constexpr double never = std::numeric_limits<double>::infinity();
constexpr double serviceTime = 10.0;
constexpr double epsilon = 1e-7;
enum class Kind { Basket, Tray };

struct Task {
    Kind kind;
    int from, to, batch;
    int pickup, delivery;
    double priority, deadline, ready, accept;
    bool planned;
};

struct Machine {
    MachineSpec spec;
    int input = 0;
    int processing = 0;
    double finish = never;
    std::deque<std::pair<int, double>> output;
    int empty = 0;
    int traysIn = 0;
    int traysOut = 0;
    std::deque<double> trayDue;
    bool inputReserved = false;
    bool outputReserved = false;
    bool trayReserved = false;
    double nextFeed = 0.0;
};

class Production {
public:
    static constexpr int warehouse = -1;
    std::vector<Machine> machines;
    int finished = 0;
    int bottleneckFinished = 0;
    int issued = 0;
    int deliveries = 0;
    int trayReturns = 0;
    double starved = 0.0;
    double blocked = 0.0;
    double both = 0.0;

    Production(const Layout& layout, int count, bool protect)
        : layout_(layout), target_(count), protect_(protect), done_(count + 1, false) {
        std::map<std::pair<int, int>, int> index;
        for (const auto& spec : layout.machines) {
            const int ordinal = index[{spec.line, spec.stage}]++;
            constexpr double first[] = {81, 302, 649, 882, 1091};
            constexpr double phase[] = {0, -1, 1};
            Machine machine{};
            machine.spec = spec;
            machine.empty = spec.outputCapacity;
            machine.nextFeed = first[spec.stage] + phase[ordinal % 3];
            if (spec.stage == 0) {
                machine.traysIn = spec.initialTrays;
                initialTrays_ += spec.initialTrays;
            }
            machines.push_back(machine);
        }
    }

    void account(double duration) {
        if (bottleneckFinished >= target_) return;
        for (const auto& m : machines) {
            if (m.spec.stage != 1 || m.processing != 0) continue;
            if (!m.input && !m.empty) both += duration;
            else if (!m.input) starved += duration;
            else if (!m.empty) blocked += duration;
        }
    }

    void finishProcessing(double now) {
        for (auto& m : machines) {
            if (!m.processing || m.finish > now + epsilon) continue;
            m.output.emplace_back(m.processing, m.finish);
            m.processing = 0;
            m.finish = never;
            if (m.spec.stage == 0) ++m.traysOut;
            if (m.spec.stage == 1) ++bottleneckFinished;
        }
    }

    void startProcessing(double now) {
        for (auto& m : machines) {
            if (!m.input || m.processing || m.empty == 0) continue;
            if (m.spec.stage == 0 && !m.traysIn) continue;
            m.processing = m.input;
            m.input = 0;
            --m.empty;
            if (m.spec.stage == 0) --m.traysIn;
            m.finish = now + m.spec.processing;
        }
    }

    std::vector<Task> candidates(double now) const {
        std::vector<Task> result;
        for (int i = 0; i < int(machines.size()); ++i) {
            const auto& m = machines[i];
            const int u = m.spec.stage;
            if (u == 0 && !m.trayDue.empty() && !m.trayReserved) {
                result.push_back({Kind::Tray, i, i, 0, m.spec.output, m.spec.input,
                                  m.trayDue.front(), m.trayDue.front() + 2 * serviceTime,
                                  now, now, false});
            }
            if (!m.inputReserved && !m.input && now + epsilon >= m.nextFeed
                && (!protect_ || u <= 1)) {
                if (u == 0 && issued < target_) {
                    result.push_back(basket(warehouse, i, issued + 1, m.nextFeed, now, true));
                } else if (u > 0) {
                    const int from = bestSource(u - 1, now);
                    if (from >= 0) {
                        const auto& source = machines[from];
                        const int batch = source.output.empty() ? source.processing : source.output.front().first;
                        result.push_back(basket(from, i, batch, m.nextFeed, now, true));
                    }
                }
            }
            if (m.output.empty() || m.outputReserved) continue;
            if (u == 4) {
                result.push_back(basket(i, warehouse, m.output.front().first, m.output.front().second, now, false));
            } else if (protect_ && u >= 1) {
                const int to = bestDestination(u + 1, now);
                if (to >= 0) {
                    result.push_back(basket(i, to, m.output.front().first, m.output.front().second, now, false));
                }
            }
        }
        std::stable_sort(result.begin(), result.end(), [](const Task& a, const Task& b) {
            return std::tie(a.priority, a.from, a.to) < std::tie(b.priority, b.from, b.to);
        });
        return result;
    }

    void reserve(const Task& t) {
        if (t.kind == Kind::Tray) {
            machines.at(t.from).trayReserved = true;
            return;
        }
        if (t.from == warehouse) {
            if (t.batch != issued + 1 || issued >= target_) throw std::logic_error("invalid raw release");
            ++issued;
        } else {
            auto& source = machines.at(t.from);
            if (source.outputReserved) throw std::logic_error("double pickup reservation");
            source.outputReserved = true;
        }
        if (t.to != warehouse) {
            auto& destination = machines.at(t.to);
            if (destination.inputReserved) throw std::logic_error("double delivery reservation");
            destination.inputReserved = true;
            if (t.planned) {
                const auto& spec = destination.spec;
                if (protect_ && spec.stage == 0) {
                    destination.nextFeed += destination.nextFeed < 100 ? 302.0 : 322.0;
                } else {
                    destination.nextFeed += spec.processing + serviceTime;
                }
            }
        }
    }

    void pickup(const Task& t, double now) {
        if (t.kind == Kind::Tray) {
            auto& m = machines.at(t.from);
            if (!m.traysOut || m.trayDue.empty() || !m.trayReserved) {
                throw std::logic_error("tray unavailable");
            }
            --m.traysOut;
            m.trayDue.pop_front();
        } else if (t.from != warehouse) {
            auto& m = machines.at(t.from);
            if (m.output.empty() || m.output.front().first != t.batch || !m.outputReserved) {
                throw std::logic_error("reserved basket not at pickup");
            }
            m.output.pop_front();
            if (m.spec.stage == 0) m.trayDue.push_back(now);
            ++m.empty;
            m.outputReserved = false;
        }
    }

    void deliver(const Task& t) {
        ++deliveries;
        if (t.kind == Kind::Tray) {
            auto& m = machines.at(t.to);
            ++m.traysIn;
            ++trayReturns;
            m.trayReserved = false;
        } else if (t.to == warehouse) {
            if (done_.at(t.batch)) throw std::logic_error("duplicate completed batch");
            done_[t.batch] = true;
            ++finished;
        } else {
            auto& m = machines.at(t.to);
            if (m.input || !m.inputReserved) throw std::logic_error("delivery slot unavailable");
            m.input = t.batch;
            m.inputReserved = false;
        }
    }

    void verify(const std::vector<int>& batchesInTransit, int traysInTransit) const {
        std::vector<int> seen(target_ + 1);
        for (int batch = 1; batch <= target_; ++batch) seen[batch] = int(done_[batch]);
        auto count = [&](int batch) { if (batch) ++seen.at(batch); };
        int trays = traysInTransit;
        for (const auto& m : machines) {
            count(m.input);
            count(m.processing);
            for (const auto& basket : m.output) count(basket.first);
            if (m.empty < 0 || m.empty + int(m.output.size()) + int(m.processing != 0) > m.spec.outputCapacity) {
                throw std::logic_error("output capacity exceeded");
            }
            if (m.spec.stage == 0) {
                if (m.traysOut != int(m.output.size() + m.trayDue.size())) {
                    throw std::logic_error("tray release mismatch");
                }
                trays += m.traysIn + m.traysOut + int(m.processing != 0);
            }
        }
        for (int batch : batchesInTransit) count(batch);
        for (int batch = 1; batch <= target_; ++batch) {
            if (seen[batch] != int(batch <= issued)) throw std::logic_error("batch conservation failed");
        }
        if (trays != initialTrays_) throw std::logic_error("tray conservation failed");
    }

private:
    const Layout& layout_;
    int target_;
    bool protect_;
    int initialTrays_ = 0;
    std::vector<bool> done_;
    int bestSource(int stage, double now) const {
        int selected = -1;
        double best = never;
        for (int i = 0; i < int(machines.size()); ++i) {
            const auto& m = machines[i];
            if (m.spec.stage != stage || m.outputReserved) continue;
            const double ready = m.output.empty() ? m.finish : std::min(now, m.output.front().second);
            if (ready < best) {
                selected = i;
                best = ready;
            }
        }
        return selected;
    }

    int bestDestination(int stage, double now) const {
        int selected = -1;
        double best = never;
        for (int i = 0; i < int(machines.size()); ++i) {
            const auto& m = machines[i];
            if (m.spec.stage != stage || m.input || m.inputReserved) continue;
            const double ready = m.processing ? m.finish : now;
            if (ready < best) {
                selected = i;
                best = ready;
            }
        }
        return selected;
    }

    Task basket(int from, int to, int batch, double priority, double now, bool planned) const {
        const double ready = from == warehouse || !machines[from].output.empty()
            ? now : machines[from].finish;
        const double accept = to != warehouse && machines[to].processing ? machines[to].finish : now;
        return {Kind::Basket, from, to, batch,
                from == warehouse ? layout_.raw : machines[from].spec.output,
                to == warehouse ? layout_.finished : machines[to].spec.input,
                priority, planned ? priority + serviceTime : priority + 2 * serviceTime,
                ready, accept, planned};
    }
};
}

