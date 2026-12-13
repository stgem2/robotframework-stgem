*** Settings ***
Documentation     Testing the air-fuel ratio requirement of an engine's fuel
...               injection system: first with hand-picked scenarios, then with
...               300 random simulations, then with OGAN.
...
...               Each test's [Documentation] holds the status it is expected to
...               end with, so run_demo.sh can verify the demo.
Library           STGEMLibrary    log_executions=10


*** Test Cases ***
Test Case: Steady Cruise
    [Documentation]    PASS GLOB: Requirement held (robustness *).
    Use Python SUT     fuel_injection.fuel_injection
    Set Requirement    always[11,50](|AFR - 14.7| < 0.455)
    Run Test           THROTTLE=[20, 20, 20, 20, 20, 20, 20, 20, 20, 20]    ENGINE_SPEED=1000

Test Case: Tip-In And Tip-Out
    [Documentation]    PASS GLOB: Requirement held (robustness *).
    Use Python SUT     fuel_injection.fuel_injection
    Set Requirement    always[11,50](|AFR - 14.7| < 0.455)
    Run Test           THROTTLE=[15, 15, 15, 40, 40, 40, 15, 15, 15, 15]    ENGINE_SPEED=1000

Test Case: Full Throttle Then Idle
    [Documentation]    PASS GLOB: Requirement held (robustness *).
    Use Python SUT     fuel_injection.fuel_injection
    Set Requirement    always[11,50](|AFR - 14.7| < 0.455)
    Run Test           THROTTLE=[8.8, 8.8, 8.8, 70, 70, 70, 8.8, 8.8, 8.8, 8.8]    ENGINE_SPEED=1000

Validate the Air-Fuel Ratio Requirement using random testing
    [Documentation]          PASS GLOB: No violation in 300 executions*
    Use Python SUT           fuel_injection.fuel_injection
    Set Requirement          always[11,50](|AFR - 14.7| < 0.455)
    Set Budget               executions=300    seconds=900
    Set Search Strategy      Uniform
    Run Test Search          seed=0

Validate the Air-Fuel Ratio Requirement using OGAN
    [Documentation]          FAIL GLOB: Requirement falsified by test *
    Use Python SUT           fuel_injection.fuel_injection
    Set Requirement          always[11,50](|AFR - 14.7| < 0.455)
    Set Budget               executions=300    seconds=900
    Set Search Strategy      OGAN    exploration=0.2
    Run Test Search          seed=0
