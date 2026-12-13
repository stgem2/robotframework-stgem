*** Settings ***
Documentation     Acceptance tests for STGEMLibrary. Each test's [Documentation]
...               holds its expected status; verify with robotstatuschecker
...               (see run_atest.sh).
Library           STGEMLibrary    log_executions=5
Library           AtestSystems.py
Library           OperatingSystem
Test Setup        Reset Call Count


*** Test Cases ***
Linear Signal And Vector Inputs Reach The Keyword
    [Documentation]    PASS GLOB: No violation in 10 executions*
    Use Keyword SUT        Echo Scenario
    Define Signal Input    s    0    10    pieces=3    horizon=6    shape=linear
    Define Vector Input    vec    3    -1    1
    Define Real Output     y    -1    11
    Define Real Output     v    -4    4
    Set Requirement        y > -1
    Set Search Strategy    Halton
    Set Budget             executions=10
    Run Test Search        seed=1
    ${calls}=    Get Call Count
    Should Be Equal As Integers    ${calls}    10

SUT Error Fails The Test By Default
    [Documentation]    FAIL GLOB: SUT failed on test 1: *rig offline*
    Use Keyword SUT        Broken Scenario
    Define Real Input      x    0    1
    Define Real Output     y    0    1
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=5
    Run Test Search

Skip Policy Continues Past SUT Errors
    [Documentation]    PASS GLOB: No violation in 5 executions*5 executions errored and were skipped.
    Use Keyword SUT        Flaky Scenario    on_sut_error=skip
    Define Real Input      x    0    1
    Define Real Output     y    0    1
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=10
    Run Test Search        seed=3

Retry Policy Recovers From A Flaky SUT
    [Documentation]    PASS GLOB: No violation in 6 executions*
    Use Keyword SUT        Flaky Scenario    on_sut_error=retry=1
    Define Real Input      x    0    1
    Define Real Output     y    0    1
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=6
    Run Test Search        seed=3
    ${calls}=    Get Call Count
    Should Be Equal As Integers    ${calls}    11

Only One Requirement Per Test Search
    [Documentation]    FAIL This test search already has a requirement. Use one STL formula per search.
    Set Requirement    x > 0
    Set Requirement    x > 1

Requirement Must Use Known Signals
    [Documentation]    FAIL GLOB: Requirement uses unknown signal(s) SPEED.*
    Use Keyword SUT        Echo Scenario
    Define Real Input      x    0    1
    Define Real Output     y    0    1
    Set Requirement        always[0,1](SPEED < 1)
    Set Budget             executions=5
    Run Test Search

Budget Is Required
    [Documentation]    FAIL No budget. Use 'Set Budget' with executions and/or seconds.
    Use Keyword SUT        Echo Scenario
    Define Real Input      x    0    1
    Define Real Output     y    0    1
    Set Requirement        y > 0
    Run Test Search

Python SUT Rejects Define Keywords
    [Documentation]    FAIL A Python SUT defines its own features; Define keywords are only for a Keyword SUT.
    Use Python SUT         atest_functions.line
    Define Real Input      x    0    1

Run Test Passes On A Hand-Picked Input
    [Documentation]    PASS GLOB: Requirement held (robustness *).
    Use Python SUT     atest_functions.line
    Set Requirement    y < 0.5
    ${result}=    Run Test    x=0.5
    Should Be Equal As Numbers    ${result}[outputs][y]    0

Run Test Fails On A Violating Input
    [Documentation]    FAIL Requirement falsified (robustness 0). Inputs: x=0.9
    Use Python SUT     atest_functions.line
    Set Requirement    y < 0.5
    Run Test    x=0.9

Run Test Needs Every Input
    [Documentation]    FAIL Run Test needs a value for each input (x): missing x; unknown z.
    Use Python SUT     atest_functions.line
    Set Requirement    y < 0.5
    Run Test    z=1

Run Test Works With A Keyword SUT
    [Documentation]    PASS GLOB: Requirement held (robustness *).
    Use Keyword SUT        Echo Scenario
    Define Signal Input    s    0    10    pieces=3    horizon=6    shape=linear
    Define Vector Input    vec    3    -1    1
    Define Real Output     y    -1    11
    Define Real Output     v    -4    4
    Set Requirement        y > -1
    Run Test    s=[1, 2, 3, 4]    vec=[0, 0.5, -0.5]

Same Seed Gives The Same Search
    [Documentation]    PASS
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=8
    ${first}=    Run Test Search    seed=11
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=8
    ${second}=    Run Test Search    seed=11
    Should Be Equal    ${first.min_robustness}    ${second.min_robustness}
    ${dir}=    Get Artifact Directory
    File Should Exist    ${dir}/campaign.json
    File Should Exist    ${dir}-2/campaign.json
    Set Test Message    ${EMPTY}

Robustness Margin Can Be Required
    [Documentation]    FAIL GLOB: Minimum robustness * is not above 0.9.
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=10
    ${result}=    Run Test Search    seed=5
    Robustness Should Be Above    ${result}    0.9

Test Timeout Stops The Search And Keeps Partial Results
    # The teardown checks the partial results; if it fails, so does the status check.
    [Documentation]    FAIL Test timeout 3 seconds exceeded.
    [Timeout]    3 seconds
    Use Keyword SUT        Slow Scenario
    Define Real Input      x    0    1
    Define Real Output     y    0    1
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=100
    Run Test Search
    [Teardown]    Partial Results Should Be Saved

Environment Variable Caps Executions
    [Documentation]    PASS GLOB: No violation in 3 executions*
    Set Environment Variable    STGEM_MAX_EXECUTIONS    3
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    Uniform
    Set Budget             executions=50
    Run Test Search
    [Teardown]    Remove Environment Variable    STGEM_MAX_EXECUTIONS

Random Models Can Be Chosen
    [Documentation]    PASS GLOB: No violation in 5 executions*
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    LHS
    Set Budget             executions=5
    Run Test Search        seed=1
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    Halton
    Set Budget             executions=5
    Run Test Search        seed=1

OGAN Generates The Tests After Exploration
    [Documentation]    PASS GLOB: No violation in 8 executions*
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    OGAN    exploration=0.5
    Set Budget             executions=8
    ${result}=    Run Test Search    seed=1
    ${generators}=    Evaluate    list($result.data['generator'])
    Should Be Equal    ${generators}[0]     Random:explore
    Should Be Equal    ${generators}[-1]    OGAN

Unknown Search Strategy Is Rejected
    [Documentation]    FAIL Unknown search strategy 'Bogus'; use Uniform, LHS, Halton, OGAN, WOGAN, Diffusion or a class path.
    Use Python SUT         atest_functions.line
    Set Requirement        y > -1
    Set Search Strategy    Bogus
    Set Budget             executions=5
    Run Test Search

Counterexamples Can Be Collected And Replayed
    [Documentation]    PASS GLOB: Requirement falsified by test * after 20 executions*
    Use Python SUT         atest_functions.line
    Set Requirement        y < 0.5
    Set Search Strategy    Uniform
    Set Budget             executions=20
    ${status}    ${message}=    Run Keyword And Ignore Error    Run Test Search    seed=1    stop_at_first=False
    Should Be Equal    ${status}    FAIL
    Should Be Equal As Integers    ${STGEM_RESULT.executions}    20
    ${best}=    Get Best Test
    Should Be True    ${best}[x] > 0.75    The worst input must violate y < 0.5.
    ${outputs}=    Replay Test    index=${best}[idx]
    Should Be Equal As Numbers    ${outputs}[y]    ${best}[y]

Falsify Requirement Is A One-Line Search
    [Documentation]    PASS GLOB: No violation in 5 executions*
    Falsify Requirement    atest_functions.line    y > -1    executions=5    strategy=Uniform    seed=2


*** Keywords ***
Partial Results Should Be Saved
    ${dir}=    Get Artifact Directory
    File Should Exist    ${dir}/campaign.json
    File Should Exist    ${dir}/tests.csv
