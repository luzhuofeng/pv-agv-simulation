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

// Exogenous cumulative raw-order release. When `enabled` is false (the default,
// which is also what happens when --release-profile is omitted) the raw
// warehouse->stage0 feed keeps the original machine-paced behaviour unchanged.
// When it is enabled, batch b may only be released at or after time[b], and only
// into a stage-0 machine that belongs to line[b]. quota[l] caps the total number
// of raw releases the whole run may issue to line l.
struct ReleaseProfile {
    bool enabled = false;
    std::vector<double> time;  // time[b]: earliest release second of batch b (indexed by batch)
    std::vector<int> line;     // line[b]: production line that owns batch b
    std::vector<int> quota;    // quota[l]: maximum raw releases on line l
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

    Production(const Layout& layout, int count, bool protect, ReleaseProfile release = {})
        : layout_(layout), target_(count), protect_(protect), release_(std::move(release)),
          done_(count + 1, false), lineIssued_(release_.quota.size(), 0),
          pendingByLine_(release_.quota.size()), rawDispatched_(count + 1, false) {
        if (release_.enabled) {
            validateRelease();
            for (int batch = 1; batch <= target_; ++batch) {
                pendingByLine_.at(release_.line.at(batch)).push_back(batch);
            }
        }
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
            if (!m.inputReserved && !m.input && rawFed(i, u, m.nextFeed, now)
                && (!protect_ || u <= 1)) {
                if (u == 0 && issued < target_) {
                    const int batch = nextRawBatch(i);
                    const double priority = release_.enabled ? release_.time.at(batch) : m.nextFeed;
                    result.push_back(basket(warehouse, i, batch, priority, now, true));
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

    void reserve(const Task& t, double now = never) {
        if (t.kind == Kind::Tray) {
            machines.at(t.from).trayReserved = true;
            return;
        }
        if (t.from == warehouse) {
            if (issued >= target_ || t.batch != nextRawBatch(t.to)) {
                throw std::logic_error("invalid raw release");
            }
            if (release_.enabled) {
                // The released batch keeps its raw id, so the line that owns it and
                // the per-line quota can be checked against the machine it is sent to.
                const int line = machines.at(t.to).spec.line;
                if (release_.line.at(t.batch) != line) {
                    throw std::logic_error("raw release line mismatch");
                }
                if (now + epsilon < release_.time.at(t.batch)) {
                    throw std::logic_error("raw release before its exogenous time");
                }
                if (line >= int(lineIssued_.size())) throw std::logic_error("unknown raw line");
                if (lineIssued_.at(line) + 1 > release_.quota.at(line)) {
                    throw std::logic_error("raw release quota exceeded");
                }
                ++lineIssued_.at(line);
                rawDispatched_.at(t.batch) = true;
            }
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
            const bool expected = release_.enabled ? rawDispatched_.at(batch) : batch <= issued;
            if (seen[batch] != int(expected)) throw std::logic_error("batch conservation failed");
        }
        if (trays != initialTrays_) throw std::logic_error("tray conservation failed");
    }

private:
    const Layout& layout_;
    int target_;
    bool protect_;
    ReleaseProfile release_;
    int initialTrays_ = 0;
    std::vector<bool> done_;
    std::vector<int> lineIssued_;
    std::vector<std::vector<int>> pendingByLine_;
    std::vector<bool> rawDispatched_;

    // Checks the frozen profile against the map and the batch count. The per-line
    // totals of the schedule are exactly the quotas that reserve() enforces.
    void validateRelease() {
        if (int(release_.time.size()) != target_ + 1 || int(release_.line.size()) != target_ + 1) {
            throw std::invalid_argument("release profile must schedule every batch id");
        }
        if (release_.quota.empty()) throw std::invalid_argument("release profile has no line quota");
        std::vector<bool> known(release_.quota.size(), false);
        for (const auto& m : layout_.machines) {
            if (m.line >= 0 && m.line < int(known.size())) known[m.line] = true;
        }
        if (std::any_of(known.begin(), known.end(), [](bool v) { return !v; })) {
            throw std::invalid_argument("release profile names a line the layout does not have");
        }
        std::vector<int> counted(release_.quota.size(), 0);
        double previous = -never;
        for (int batch = 1; batch <= target_; ++batch) {
            const double when = release_.time.at(batch);
            const int line = release_.line.at(batch);
            if (!std::isfinite(when) || when < 0.0 || when < previous) {
                throw std::invalid_argument("release profile times must be finite and ordered");
            }
            if (line < 0 || line >= int(release_.quota.size())) {
                throw std::invalid_argument("release profile uses an unknown line");
            }
            previous = when;
            ++counted[line];
        }
        if (counted != release_.quota) {
            throw std::invalid_argument("release profile per-line totals do not match its quota");
        }
        int total = 0;
        for (const int value : release_.quota) total += value;
        if (total != target_) throw std::invalid_argument("release profile quota does not cover every batch");
    }

    // Within each line, orders become eligible by their frozen release times.
    // A blocked line does not hold up orders already released to other lines.
    int nextRawBatch(int index) const {
        if (!release_.enabled) return issued + 1;
        const int line = machines.at(index).spec.line;
        const auto& pending = pendingByLine_.at(line);
        const auto offset = static_cast<std::size_t>(lineIssued_.at(line));
        return offset < pending.size() ? pending[offset] : target_ + 1;
    }

    bool rawFed(int index, int stage, double nextFeed, double now) const {
        if (!release_.enabled || stage != 0) return now + epsilon >= nextFeed;
        const int batch = nextRawBatch(index);
        return batch <= target_ && now + epsilon >= release_.time.at(batch);
    }

public:
    // Diagnostics for the harness: raw releases actually reserved per line.
    const ReleaseProfile& release() const { return release_; }
    int lineIssued(int line) const { return lineIssued_.at(line); }

private:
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

