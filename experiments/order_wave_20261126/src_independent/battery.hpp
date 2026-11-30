#pragma once

#include "production.hpp"

namespace pv {
struct BatteryModel {
    double capacityWh = 0.0;
    double emptyW = 250.0;
    double loadedW = 350.0;
    double serviceW = 120.0;
    double waitW = 60.0;
    double chargeW = 500.0;
    double reserveFraction = 0.15;
    double chargeFraction = 0.30;

    bool enabled() const { return capacityWh > 0; }
    double reserve() const { return capacityWh * reserveFraction; }

    bool valid() const {
        return std::isfinite(capacityWh) && capacityWh >= 0
            && std::isfinite(emptyW) && emptyW > 0 && std::isfinite(loadedW) && loadedW > 0
            && std::isfinite(serviceW) && serviceW >= 0 && std::isfinite(waitW) && waitW >= 0
            && std::isfinite(chargeW) && chargeW > 0
            && reserveFraction >= 0 && reserveFraction < chargeFraction && chargeFraction < 1
            && std::isfinite(capacityWh * 3600.0 / chargeW);
    }

    double energy(double empty, double loaded, double service, double wait) const {
        return (empty * emptyW + loaded * loadedW + service * serviceW + wait * waitW) / 3600.0;
    }

    double planned(const Path& path, double dispatched, double picked, double delivered,
                   double begin, double end) const {
        auto overlap = [&](double a, double b) {
            return std::max(0.0, std::min(end, b) - std::max(begin, a));
        };
        double empty = 0.0;
        double loaded = 0.0;
        for (std::size_t i = 1; i < path.size(); ++i) {
            const double depart = path[i - 1].departure;
            const double arrive = path[i].arrival;
            const double moving = overlap(depart, arrive);
            const double loadedMoving = overlap(std::max(depart, picked), std::min(arrive, delivered));
            empty += moving - loadedMoving;
            loaded += loadedMoving;
        }
        const double service = overlap(picked - serviceTime, picked)
                             + overlap(delivered - serviceTime, delivered);
        const double wait = std::max(0.0, overlap(dispatched, path.back().departure)
                                          - empty - loaded - service);
        return energy(empty, loaded, service, wait);
    }
};

struct BatteryState {
    double remainingWh = 0.0;
    double chargeStart = 0.0;
    double chargeEnd = never;

    bool charging() const { return std::isfinite(chargeEnd); }
};
}
