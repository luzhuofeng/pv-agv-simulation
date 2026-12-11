cmake_minimum_required(VERSION 3.16)
project(PvAgvSimulation LANGUAGES CXX)
add_executable(pv_agv main.cpp)
target_compile_features(pv_agv PRIVATE cxx_std_17)
if(MSVC)
  target_compile_options(pv_agv PRIVATE /W4)
else()
  target_compile_options(pv_agv PRIVATE -Wall -Wextra -Wpedantic)
endif()
configure_file(layout.txt layout.txt COPYONLY)
configure_file(layout_three_lines.txt layout_three_lines.txt COPYONLY)
enable_testing()
add_executable(traffic_policy test_traffic_policy.cpp)
target_compile_features(traffic_policy PRIVATE cxx_std_17)
add_test(NAME traffic_policy COMMAND traffic_policy)
add_executable(dqn_components test_dqn_components.cpp)
target_compile_features(dqn_components PRIVATE cxx_std_17)
if(MSVC)
  target_compile_options(dqn_components PRIVATE /W4)
else()
  target_compile_options(dqn_components PRIVATE -Wall -Wextra -Wpedantic)
endif()
add_test(NAME dqn_components COMMAND dqn_components)
add_executable(cbs_small_map cbs_small_map.cpp)
target_compile_features(cbs_small_map PRIVATE cxx_std_17)
add_test(NAME cbs_small_map COMMAND cbs_small_map)
# Original single-line regression cases.
add_test(NAME one_vehicle COMMAND pv_agv layout.txt full 1 3 0.8 42)
add_test(NAME multiple_vehicles COMMAND pv_agv layout.txt full 9 12 0.8 42)
# Layout consistency: machine count, private berths, shared capacity of the
# bidirectional tracks, reachability and single connected component.
add_test(NAME three_lines_layout_check COMMAND pv_agv layout_three_lines.txt check)
add_test(NAME legacy_layout_check COMMAND pv_agv layout.txt check)
# Cross-line dispatch with three strategies and different fleet sizes. Every case
# must finish its batches and keep both material and reservation invariants.
add_test(NAME three_lines_full_small_fleet COMMAND pv_agv layout_three_lines.txt full 6 30 0.8 42)
add_test(NAME three_lines_assign_medium_fleet COMMAND pv_agv layout_three_lines.txt assign 12 60 0.8 42)
add_test(NAME three_lines_plain_p22 COMMAND pv_agv layout_three_lines.txt a 9 45 0.8 42)
add_test(NAME three_lines_basic_baseline COMMAND pv_agv layout_three_lines.txt b 4 20 0.8 42)
# Eight-hour production window: the run must reach the horizon and stay valid.
add_test(NAME three_lines_shift_window COMMAND pv_agv layout_three_lines.txt full 12 1200 0.8 42
         --horizon=28800)
# Return-trip dispatch must keep every conservation invariant as well.
add_test(NAME three_lines_chain_conservation COMMAND pv_agv layout_three_lines.txt full 6 30 0.8 42
         --chain)
add_test(NAME three_lines_chain_large_fleet COMMAND pv_agv layout_three_lines.txt full 24 60 0.8 42
         --chain)
add_test(NAME battery_dispatch_and_recharge COMMAND ${CMAKE_COMMAND}
         -DSIM=$<TARGET_FILE:pv_agv> -P ${CMAKE_CURRENT_SOURCE_DIR}/test_battery.cmake)
add_test(NAME rolling_replan_and_charge_priority COMMAND ${CMAKE_COMMAND}
         -DSIM=$<TARGET_FILE:pv_agv>
         -DLAYOUT=${CMAKE_CURRENT_BINARY_DIR}/layout_three_lines.txt
         -P ${CMAKE_CURRENT_SOURCE_DIR}/test_rolling_replan.cmake)

# Frozen independent-line release experiment used for reproduction.
add_executable(pv_agv_order_wave experiments/order_wave_20261126/src_independent/main.cpp)
target_compile_features(pv_agv_order_wave PRIVATE cxx_std_17)

# Unified transport benchmark with optional yielding of blocking idle AGVs.
add_executable(pv_deadlock_c experiments/deadlock/benchmark.cpp)
target_compile_features(pv_deadlock_c PRIVATE cxx_std_17)
target_include_directories(pv_deadlock_c PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
if(MSVC)
  target_compile_options(pv_deadlock_c PRIVATE /W4)
else()
  target_compile_options(pv_deadlock_c PRIVATE -Wall -Wextra -Wpedantic)
endif()
