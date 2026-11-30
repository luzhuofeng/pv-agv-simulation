#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <fstream>
#include <iomanip>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

namespace pv {

class DqnAgent {
public:
    static constexpr int featureCount = 32;
    static constexpr int actionCount = 5;
    using Features = std::array<double, featureCount>;
    using Mask = std::array<bool, actionCount>;
    using Values = std::array<double, actionCount>;

    struct Transition {
        Features state{};
        int action = -1;
        double reward = 0;
        Features next{};
        Mask nextMask{};
        bool done = false;
        double discount = 0.99;
    };

    explicit DqnAgent(unsigned seed, bool improved = true)
        : rng_(seed), improved_(improved), replay_(replayCapacity) {
        std::uniform_real_distribution<double> inputWeights(-std::sqrt(6.0 / featureCount),
                                                            std::sqrt(6.0 / featureCount));
        std::uniform_real_distribution<double> outputWeights(-0.10, 0.10);
        for (int i = 0; i < hidden * featureCount; ++i) online_.weights[i] = inputWeights(rng_);
        for (int i = outputWeightsOffset; i < outputBiasOffset; ++i) online_.weights[i] = outputWeights(rng_);
        target_ = online_;
    }

    Values qValues(const Features& state) const { return online_.forward(state).values; }

    int choose(const Features& state, const Mask& mask, int guide = -1, bool training = false) {
        Values scores = qValues(state);
        if (!training) return best(scores, mask);

        const double exploration = epsilon();
        if (improved_ && guide >= 0 && guide < actionCount && mask[guide]) {
            constexpr double guideWeight = 0.6;
            for (double& score : scores) score *= 1.0 - guideWeight;
            scores[guide] += guideWeight * 10.0 * exploration;
        }
        const int greedy = best(scores, mask);
        if (greedy < 0 || unit_(rng_) >= exploration) return greedy;

        // The exploratory branch uses Boltzmann sampling in the improved mode.
        Values weights{};
        const double temperature = 0.5 + 2.0 * exploration;
        for (int i = 0; i < actionCount; ++i) {
            if (!mask[i]) continue;
            weights[i] = improved_ ? std::exp((scores[i] - scores[greedy]) / temperature) : 1.0;
        }
        return std::discrete_distribution<int>(weights.begin(), weights.end())(rng_);
    }

    void observe(const Transition& transition) {
        if (transition.action < 0 || transition.action >= actionCount ||
            !std::isfinite(transition.reward) || !std::isfinite(transition.discount) ||
            transition.discount < 0 || transition.discount > 1 ||
            !finite(transition.state) || !finite(transition.next) ||
            (!transition.done && std::none_of(transition.nextMask.begin(), transition.nextMask.end(),
                                               [](bool allowed) { return allowed; }))) {
            throw std::invalid_argument("invalid DQN transition");
        }
        const std::size_t slot = samples_ % replayCapacity;
        replay_[slot] = transition;
        setPriority(slot, improved_ ? maxPriority_ : 1.0);
        ++samples_;
        if (samples_ >= warmup && samples_ % trainPeriod == 0) trainBatch();
    }

    std::size_t samples() const { return samples_; }
    std::size_t updates() const { return updates_; }
    double loss() const { return loss_; }
    bool improved() const { return improved_; }
    double epsilon() const { return 0.05 + 0.85 * std::exp(-static_cast<double>(samples_) / 15000.0); }

    void save(const std::string& filename) const {
        std::ofstream output(filename);
        if (!output) throw std::runtime_error("cannot write DQN model: " + filename);
        output << "PV-DQN 1 " << featureCount << ' ' << hidden << ' ' << actionCount << ' '
               << static_cast<int>(improved_) << '\n' << std::setprecision(17);
        for (double weight : online_.weights) output << weight << '\n';
        output.close();
        if (!output) throw std::runtime_error("failed to write DQN model: " + filename);
    }

    void load(const std::string& filename) {
        std::ifstream input(filename);
        if (!input) throw std::runtime_error("cannot read DQN model: " + filename);
        std::string magic;
        int version = 0, inputSize = 0, hiddenSize = 0, actions = 0, variant = -1;
        if (!(input >> magic >> version >> inputSize >> hiddenSize >> actions >> variant) ||
            magic != "PV-DQN" || version != 1 || inputSize != featureCount ||
            hiddenSize != hidden || actions != actionCount || (variant != 0 && variant != 1)) {
            throw std::runtime_error("incompatible DQN model: " + filename);
        }
        Network loaded;
        for (double& weight : loaded.weights) {
            if (!(input >> weight) || !std::isfinite(weight)) {
                throw std::runtime_error("invalid DQN model weights: " + filename);
            }
        }
        std::string extra;
        if (input >> extra) throw std::runtime_error("unexpected DQN model data: " + filename);
        online_ = target_ = loaded;
        improved_ = variant == 1;
        samples_ = updates_ = 0;
        loss_ = 0;
        maxPriority_ = 1;
        tree_.fill(0);
        firstMoment_.fill(0);
        secondMoment_.fill(0);
    }

private:
    static constexpr int hidden = 32;
    static constexpr int hiddenBiasOffset = hidden * featureCount;
    static constexpr int outputWeightsOffset = hiddenBiasOffset + hidden;
    static constexpr int outputBiasOffset = outputWeightsOffset + actionCount * hidden;
    static constexpr int parameterCount = outputBiasOffset + actionCount;
    static constexpr std::size_t replayCapacity = 8192;
    static constexpr std::size_t warmup = 64;
    static constexpr std::size_t trainPeriod = 4;
    static constexpr std::size_t batchSize = 32;
    static constexpr std::size_t targetPeriod = 100;
    using Parameters = std::array<double, parameterCount>;

    struct Activation {
        std::array<double, hidden> features{};
        Values values{};
    };

    struct Network {
        Parameters weights{};

        Activation forward(const Features& input) const {
            Activation result;
            for (int j = 0; j < hidden; ++j) {
                double sum = weights[hiddenBiasOffset + j];
                for (int i = 0; i < featureCount; ++i) sum += weights[j * featureCount + i] * input[i];
                result.features[j] = std::max(0.0, sum);
            }
            for (int a = 0; a < actionCount; ++a) {
                double sum = weights[outputBiasOffset + a];
                for (int j = 0; j < hidden; ++j) {
                    sum += weights[outputWeightsOffset + a * hidden + j] * result.features[j];
                }
                result.values[a] = sum;
            }
            return result;
        }

        void addGradient(const Features& input, const Activation& activation, int action,
                         double outputDerivative, Parameters& gradient) const {
            gradient[outputBiasOffset + action] += outputDerivative;
            for (int j = 0; j < hidden; ++j) {
                const int index = outputWeightsOffset + action * hidden + j;
                gradient[index] += outputDerivative * activation.features[j];
                if (activation.features[j] <= 0) continue;
                const double hiddenDerivative = outputDerivative * weights[index];
                gradient[hiddenBiasOffset + j] += hiddenDerivative;
                for (int i = 0; i < featureCount; ++i) {
                    gradient[j * featureCount + i] += hiddenDerivative * input[i];
                }
            }
        }
    };

    std::mt19937 rng_;
    bool improved_;
    std::uniform_real_distribution<double> unit_{0.0, 1.0};
    Network online_, target_;
    std::vector<Transition> replay_;
    std::array<double, 2 * replayCapacity> tree_{};
    Parameters firstMoment_{}, secondMoment_{};
    std::size_t samples_ = 0, updates_ = 0;
    double maxPriority_ = 1, loss_ = 0;

    static bool finite(const Features& values) {
        return std::all_of(values.begin(), values.end(), [](double value) { return std::isfinite(value); });
    }

    static int best(const Values& values, const Mask& mask) {
        int selected = -1;
        for (int i = 0; i < actionCount; ++i) {
            if (mask[i] && (selected < 0 || values[i] > values[selected])) selected = i;
        }
        return selected;
    }

    void setPriority(std::size_t slot, double priority) {
        std::size_t index = slot + replayCapacity;
        tree_[index] = priority;
        for (index /= 2; index != 0; index /= 2) tree_[index] = tree_[2 * index] + tree_[2 * index + 1];
    }

    std::size_t samplePriority(double mass) const {
        std::size_t index = 1;
        while (index < replayCapacity) {
            index *= 2;
            if (mass >= tree_[index]) {
                mass -= tree_[index];
                ++index;
            }
        }
        return index - replayCapacity;
    }

    void trainBatch() {
        const std::size_t size = std::min(samples_, replayCapacity);
        const double totalPriority = tree_[1];
        const double beta = std::min(1.0, 0.4 + 0.6 * updates_ / 30000.0);
        std::array<std::size_t, batchSize> slots{};
        std::array<double, batchSize> weights{}, priorities{};
        double maxWeight = 0;
        for (std::size_t i = 0; i < batchSize; ++i) {
            const double mass = (i + unit_(rng_)) / batchSize * totalPriority;
            slots[i] = improved_ ? samplePriority(std::min(mass, std::nextafter(totalPriority, 0.0)))
                                 : std::uniform_int_distribution<std::size_t>(0, size - 1)(rng_);
            const double probability = tree_[slots[i] + replayCapacity] / totalPriority;
            weights[i] = improved_ ? std::pow(size * probability, -beta) : 1.0;
            maxWeight = std::max(maxWeight, weights[i]);
        }

        Parameters gradient{};
        loss_ = 0;
        for (std::size_t i = 0; i < batchSize; ++i) {
            const auto& transition = replay_[slots[i]];
            double expected = transition.reward;
            if (!transition.done) {
                const auto targetValues = target_.forward(transition.next).values;
                const auto selectionValues = improved_ ? qValues(transition.next) : targetValues;
                const int selected = best(selectionValues, transition.nextMask);
                expected += transition.discount * targetValues[selected];
            }
            const auto activation = online_.forward(transition.state);
            const double error = activation.values[transition.action] - expected;
            if (!std::isfinite(error)) throw std::runtime_error("nonfinite DQN TD error");
            const double weight = weights[i] / maxWeight;
            const double absolute = std::abs(error);
            loss_ += weight * (absolute < 1 ? 0.5 * error * error : absolute - 0.5) / batchSize;
            online_.addGradient(transition.state, activation, transition.action,
                                weight * std::clamp(error, -1.0, 1.0) / batchSize, gradient);
            priorities[i] = std::pow(absolute + 1e-3, 0.6);
        }
        if (improved_) {
            for (std::size_t i = 0; i < batchSize; ++i) {
                setPriority(slots[i], priorities[i]);
                maxPriority_ = std::max(maxPriority_, priorities[i]);
            }
        }
        ++updates_;
        constexpr double learningRate = 0.001;
        const double correction1 = 1 - std::pow(0.9, static_cast<double>(updates_));
        const double correction2 = 1 - std::pow(0.999, static_cast<double>(updates_));
        for (int i = 0; i < parameterCount; ++i) {
            firstMoment_[i] = 0.9 * firstMoment_[i] + 0.1 * gradient[i];
            secondMoment_[i] = 0.999 * secondMoment_[i] + 0.001 * gradient[i] * gradient[i];
            online_.weights[i] -= learningRate * (firstMoment_[i] / correction1) /
                                  (std::sqrt(secondMoment_[i] / correction2) + 1e-8);
        }
        if (updates_ % targetPeriod == 0) target_ = online_;
    }
};

}  // namespace pv
