execute_process(
  COMMAND "${SIM}" "${LAYOUT}" full 24 40 0.8 17
          --replan-interval=12 --congestion-weight=3 --battery-wh=40
          --battery-charge-at=0.45 --charge-traffic-priority
  RESULT_VARIABLE status
  OUTPUT_VARIABLE summary
  ERROR_VARIABLE diagnostics
)
if(NOT status EQUAL 0 OR NOT summary MATCHES "^full,24,40,0[.]8000,17,1,[^,]+,40,")
  message(FATAL_ERROR "Rolling replanning scenario did not finish cleanly.\n${summary}\n${diagnostics}")
endif()
if(NOT diagnostics MATCHES "rolling_replan attempts=[1-9][0-9]* commits=[1-9][0-9]* priority_attempts=[1-9][0-9]*")
  message(FATAL_ERROR "The scenario did not exercise the expected replan behaviors.\n${diagnostics}")
endif()

execute_process(
  COMMAND "${SIM}" "${LAYOUT}" full 2 1 0.8 17 --charge-traffic-priority
  RESULT_VARIABLE invalid_status
  ERROR_VARIABLE invalid_diagnostics
)
if(NOT invalid_status EQUAL 2 OR NOT invalid_diagnostics MATCHES "requires --replan-interval and --battery-wh")
  message(FATAL_ERROR "Priority settings without prerequisites were not rejected.\n${invalid_diagnostics}")
endif()
