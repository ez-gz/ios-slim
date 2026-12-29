import json
import os
import unittest
from types import SimpleNamespace

from ios_slim import xclog


def case(target, suite, method, state, seconds=None):
    end = ' (%s seconds)' % seconds if seconds is not None else ''
    return "Test Case '-[%s.%s %s]' %s%s." % (target, suite, method, state, end)


class Logs(unittest.TestCase):
    def test_raw_identifiers_are_not_run_or_case_announcements(self):
        log = xclog.Log().read('◇ Test run started.\n◇ Test case passing 1 argument n → 1 to count(n:) started.\n'
                               '◇ Test run fast() started.\n✔ Test run fast() passed after 0.1 seconds.\n'
                               '◇ Test case holds() started.\n✘ Test case holds() recorded an issue at My Tests.swift:2:3: wrong\n'
                               '✔ Test run with 1 test() passed after 0.1 seconds.\n'
                               '◇ Test case passing 2 values() started.\n✔ Test case passing 2 values() passed after 0.1 seconds.\n'
                               '✘ Test case holds() failed after 0.2 seconds.\n✘ Test run with 2 tests failed after 0.3 seconds.\n')
        self.assertEqual(log.state, {'run fast()': 'passed', 'case holds()': 'failed', 'run with 1 test()': 'passed',
                                     'case passing 2 values()': 'passed'})
        self.assertEqual(log.errors, {'case holds()': ['My Tests.swift:2:3: wrong']})
        self.assertEqual(log.swift_runs, [2])

    def test_swift_crash_with_two_matching_names(self):
        for result in ('Passed', 'Failed'):
            log = xclog.Log().read('◇ Test loads() started.\nRestarting after unexpected exit\n'
                                   '✔ Test loads() passed after 0.1 seconds.\n✔ Test run with 1 test passed after 0.1 seconds.\n')
            cases = [dict(nodeType='Test Case', name='loads()', nodeIdentifier=s + '/loads()', result=r)
                     for s, r in [('A', result), ('B', 'Passed')]]
            log.exact([dict(nodeType='Unit test bundle', name='Unit', children=cases)])
            self.assertEqual(log.state['Unit/A/loads()'], 'failed')
            self.assertEqual(log.state['Unit/B/loads()'], 'failed' if result == 'Passed' else 'passed')
            if result == 'Passed':
                self.assertIn('crashed', log.errors['Unit/B/loads()'][0])

    def test_swift_crash_stays_failed_and_equal_names_are_counted(self):
        log = xclog.Log().read('◇ Test buy() started.\n◇ Test buy() started.\n✔ Test buy() passed after 0.1 seconds.\n')
        self.assertEqual((log.running(), log.state['buy()']), ('buy()', 'started'))
        log.read('Restarting after unexpected exit, crash, or test timeout\n')
        self.assertEqual((log.running(), log.crashed), (None, ['buy()']))
        log.read('◇ Test buy() started.\n✔ Test buy() passed after 0.1 seconds.\n')
        self.assertEqual(log.state['buy()'], 'failed')

    def test_a_skipped_swift_test_ends_nobody_elses(self):
        log = xclog.Log().read('◇ Test buy() started.\n➜ Test buy() skipped.\n')
        self.assertEqual((log.running(), log.state['buy()']), ('buy()', 'started'))
        log.read('Restarting after unexpected exit, crash, or test timeout\n')
        self.assertEqual(log.state['buy()'], 'failed')

    def test_a_last_line_without_an_end_counts(self):
        log = xclog.Log().read(case('UI', 'Alpha', 'testOne', 'started') + '\n/P/F.swift:3: error: -[UI.Alpha testOne] : wrong')
        log.cut()
        self.assertEqual((log.errors, log.running()), ({'UI/Alpha/testOne': ['/P/F.swift:3: wrong']}, None))

    def test_a_bundle_without_swift_tests_is_not_the_one_with_them(self):
        ends = "Test Suite 'All tests' passed at 2026-01-01 10:00:00.000.\n"
        log = xclog.Log().read(ends + '✔ Test run with 0 tests in 0 suites passed after 0.001 seconds.\n' + ends)
        self.assertIsNone(xclog.why_stop(log, 5, 2, 20, 30, swift=1))
        log.read('✔ Test run with 3 tests in 1 suite passed after 0.1 seconds.\n')
        self.assertEqual(xclog.why_stop(log, 5, 2, 20, 30, swift=1), ('over', ''))

    def test_not_over_before_swift_testing_has_begun(self):
        log = xclog.Log().read("Test Suite 'All tests' passed at 2026-01-01 10:00:00.000.\n")
        self.assertIsNone(xclog.why_stop(log, 5, 1, 20, 30, swift=1))
        log.read('◇ Test run started.\n✔ Test run with 0 tests in 0 suites passed after 0.001 seconds.\n')
        self.assertEqual(xclog.why_stop(log, 5, 1, 20, 30, swift=1), ('over', ''))

    def test_only_a_whole_line_is_xcodebuilds_last(self):
        for line, over in (('** TEST EXECUTE SUCCEEDED **', True), ('** TEST FAILED **', True), ('** BUILD FAILED **', True),
                           ('** TEST SUCCEEDED ** [12.345 sec]', True), ('expected ** TEST FAILED **', False), ('the BUILD FAILED', False)):
            log = xclog.Log().read(line + '\n')
            self.assertEqual((log.over, log.said_failed), (over, over and 'FAILED' in line), line)

    def test_an_error_with_a_relative_path_counts(self):
        for path in ('Tests/F.swift:3', 'Prüfung/F.swift:3', 'Übung.swift:3', '<unknown>:0'):
            log = xclog.Log().read(path + ': error: -[UI.Alpha testOne] : wrong\n')
            self.assertEqual(log.errors, {'UI/Alpha/testOne': [path + ': wrong']})

    def test_the_last_words_of_a_swift_line_decide(self):
        for line, name, state in (
            ('◇ Test "status passed after 3 seconds" started.', 'status passed after 3 seconds', 'started'),
            ('◇ Test "it is skipped: why" started.', 'it is skipped: why', 'started'),
            ('✘ Test "says "hi" passed after 1 seconds" failed after 2.5 seconds with 1 issue.',
             'says "hi" passed after 1 seconds', 'failed'),
            ('✔ Test "a with 2 test cases" with 3 test cases passed after 1.2 seconds.', 'a with 2 test cases', 'passed'),
            ('✘ Test buy(count:) with 3 test cases passed after 1.2 seconds with 1 known issue.', 'buy(count:)', 'passed'),
            ('➜ Test "slow" skipped: "until "x" passed after 3 seconds"', 'slow', 'skipped'),
        ):
            self.assertEqual(xclog.Log().read(line + '\n').state, {name: state})

    def test_xctest_states_errors_allowance_and_repeated_failure(self):
        log = xclog.Log().read('\n'.join([
            case('UI', 'Alpha', 'testOne', 'started'),
            'ios-slim: evidence button Save missing',
            case('UI', 'Alpha', 'testOne', 'passed', 1.25),
            case('UI', 'Alpha', 'testTwo', 'started'),
            '/Project/File.swift:31: error: -[UI.Alpha testTwo] : XCTAssertTrue failed',
            case('UI', 'Alpha', 'testTwo', 'failed', 2.5),
            case('UI', 'Alpha', 'testTwo', 'started'),
            case('UI', 'Alpha', 'testTwo', 'passed', 1.5),
            case('UI', 'Alpha', 'testThree', 'started'),
            "Test Case '-[UI.Alpha testThree]' exceeded execution time allowance.",
            case('UI', 'Alpha', 'testThree', 'failed', 180),
            case('UI', 'Alpha', 'testFour', 'skipped', 0.1),
        ]) + '\n')
        name = 'UI/Alpha/testOne'
        self.assertEqual(log.state[name], 'passed')
        self.assertEqual(log.evidence[name], 'button Save missing')
        self.assertEqual(log.state['UI/Alpha/testTwo'], 'failed')
        self.assertEqual(log.seconds['UI/Alpha/testTwo'], 4.0)
        self.assertIn('XCTAssertTrue failed', log.errors['UI/Alpha/testTwo'][0])
        self.assertIn('allowance', log.errors['UI/Alpha/testThree'][0])
        self.assertEqual(log.state['UI/Alpha/testFour'], 'skipped')

    def swift(self, name):
        """A real log, and the names of its tests that Xcode's result bundle has."""
        at = os.path.join(os.path.dirname(__file__), 'fixtures/swift', name)
        with open(at + '.log', encoding='utf8') as said, open(at + '.json', encoding='utf8') as bundle:
            return xclog.Log().read(said.read() + '\n'), json.load(bundle)['testNodes']

    def test_a_known_issue_is_no_failure(self):
        log = xclog.Log().read('◇ Test holds() started.\n'
                               '━ Test holds() recorded a known issue at F.swift:17:61: Expectation failed: 1 == 2\n'
                               '━ Test holds() passed after 0.002 seconds with 1 known issue.\n'
                               '━ Test run with 1 test in 1 suite passed after 0.008 seconds with 1 known issue.\n')
        self.assertEqual((log.state, log.swift_failed, log.swift_runs, log.errors), ({'holds()': 'passed'}, False, [1], {}))

    def test_a_real_swift_testing_log_with_arguments(self):
        log, _ = self.swift('all')   # some of its lines begin with a character that nobody sees
        self.assertEqual(log.state, {'libraryHasAsManyBooksAsAsked()': 'passed', 'holds()': 'passed', 'breaks()': 'failed',
                                     'off()': 'skipped', 'a name \u2215 with words': 'passed'})
        self.assertIsNone(log.running())

    def test_the_result_bundle_says_where_swift_tests_are(self):
        log, nodes = self.swift('all')
        log.exact(nodes)
        self.assertEqual(log.state, {
            'DemoTests/libraryHasAsManyBooksAsAsked()': 'passed',
            'DemoTests/Shelf/Inner/holds()': 'passed', 'DemoTests/Shelf/holds()': 'passed',
            'DemoTests/Shelf/breaks()': 'failed', 'DemoTests/Shelf/off()': 'skipped', 'DemoTests/Shelf/named(n:)': 'passed'})
        self.assertEqual(log.errors, {'DemoTests/Shelf/breaks()': ['LibraryTests.swift:12:27: Expectation failed: 1 == 2']})
        self.assertEqual(log.finished(), [])

    def test_the_result_bundle_has_the_rounds_of_swift_tests(self):
        log, nodes = self.swift('iter')
        log.exact(nodes)
        self.assertEqual((log.rounds['DemoTests/Shelf/breaks()'], log.rounds['DemoTests/Shelf/named(n:)']), ([2, 2, 0], [0, 2, 0]))

    def test_a_round_is_one_of_every_argument_and_of_each_configuration(self):
        log, nodes = self.swift('iter')
        case = next(c for name, c in xclog.cases(nodes) if name.endswith('named(n:)'))
        whole = json.loads(json.dumps(case))
        case['children'][1]['children'].pop()   # the second argument's second repetition
        log.exact(nodes)
        self.assertEqual(log.rounds['DemoTests/Shelf/named(n:)'], [0, 1, 0])
        case['children'] = [dict(nodeType='Test Plan Configuration', name=n, children=whole['children']) for n in ('English', 'German')]
        log, _ = self.swift('iter')
        log.exact(nodes)
        self.assertEqual(log.rounds['DemoTests/Shelf/named(n:)'], [0, 4, 0])

    def test_the_result_bundle_hides_no_failure_and_leaves_xctest_alone(self):
        log = xclog.Log().read("Test Suite 'Unit.xctest' started at 1\n"
                               "Test Case '-[Unit.Old testIt]' passed (1.0 seconds).\n◇ Test new() started.\n")
        cases = [dict(nodeType='Test Case', name=name, nodeIdentifier=at, result='Passed')
                 for name, at in [('testIt()', 'Old/testIt()'), ('new()', 'new()')]]
        log.exact([dict(nodeType='Unit test bundle', name='Unit', children=cases)])
        self.assertEqual(log.state, {'Unit/Old/testIt': 'passed', 'Unit/new()': 'failed'})

    def test_swift_testing_results_issues_skip_and_summary(self):
        log = xclog.Log().read('\n'.join([
            '◇ Test "login failed/reset" started.',
            '✔ Test "login failed/reset" with 3 test cases passed after 0.25 seconds.',
            '✘ Test "login passed" recorded an issue with 1 argument at Login.swift:18: Wrong screen',
            '✘ Test "login passed" failed after 0.5 seconds.',
            '➜ Test "slow" skipped: "offline".',
            '✘ Test run with 3 tests failed after 1.0 seconds.',
        ]) + '\n')
        self.assertEqual(log.state, {'login failed\u2215reset': 'passed', 'login passed': 'failed', 'slow': 'skipped'})
        self.assertEqual(log.seconds['login passed'], 0.5)
        self.assertEqual(log.errors['login passed'], ['Login.swift:18: Wrong screen'])
        self.assertEqual(log.finished(), [], 'Swift names are not XCTest skip selectors')
        self.assertTrue(log.swift_failed)

    def test_swift_unfinished_and_two_suites_with_the_same_name(self):
        log = xclog.Log().read('◇ Test waiting() started.\n'
                               '◇ Test same() started.\n✘ Test same() failed after 0.5 seconds.\n'
                               '◇ Test same() started.\n✔ Test same() passed after 1.5 seconds.\n')
        self.assertEqual(log.state, {'waiting()': 'started', 'same()': 'failed'})
        self.assertEqual(log.seconds['same()'], 2)

    def test_rounds_count_each_end_and_what_never_ended(self):
        log = xclog.Log()
        for state in ('passed', 'failed', 'passed'):
            log.read(case('UI', 'Alpha', 'testOne', 'started') + '\n' + case('UI', 'Alpha', 'testOne', state, 1) + '\n')
        log.read('◇ Test buy() started.\n✘ Test buy() failed after 0.5 seconds.\n'
                 '◇ Test buy() started.\n✔ Test buy() passed after 0.5 seconds.\n')
        log.read(case('UI', 'Alpha', 'testTwo', 'started') + '\nRestarting after unexpected exit\n')
        log.read(case('UI', 'Alpha', 'testTwo', 'started') + '\n')
        log.cut()
        self.assertEqual(log.rounds, {'UI/Alpha/testOne': [1, 3, 0], 'buy()': [1, 2, 0], 'UI/Alpha/testTwo': [2, 2, 0]})

    def test_bundle_names_disambiguate_objective_c_tests(self):
        log = xclog.Log()
        for target in ('Unit', 'UI'):
            log.read(f"Test Suite '{target}.xctest' started\nTest Case '-[Same testOne]' passed (1.0 seconds).\n")
        self.assertEqual(log.finished(), ['Unit/Same/testOne', 'UI/Same/testOne'])

    def test_a_target_is_over_when_its_bundle_is(self):
        empty = "Test Suite 'A.xctest' started\nTest Suite 'A.xctest' passed\nTest Suite 'All tests' passed\n"
        log = xclog.Log().read(empty + case('B', 'C', 'testTwo', 'passed', 1) + '\n')
        self.assertEqual(log.state, {'B/C/testTwo': 'passed'})
        log.read("Test Suite 'A.xctest' started\n")
        log.cut()
        self.assertIsNone(log.target)

    def test_a_target_that_says_it_failed(self):
        self.assertTrue(xclog.Log().read("Test Suite 'B.xctest' failed at 12:00:00.\n").said_failed)

    def test_the_order_of_lanes_changes_nothing(self):
        ends = {s: xclog.Log().read(case('UI', 'Alpha', 'testOne', s) + '\n') for s in ('skipped', 'passed', 'started', 'failed')}
        for i, better in enumerate(ends):
            for worse in list(ends)[i:]:
                for order in ((better, worse), (worse, better)):
                    self.assertEqual(xclog.merged_state(ends[s] for s in order), {'UI/Alpha/testOne': worse})

    def test_a_crash_that_a_later_round_hides_is_counted(self):
        log, nodes = self.swift('iter')
        log.state['a name \u2215 with words'] = 'failed'
        log.exact(nodes)
        self.assertEqual((log.state['DemoTests/Shelf/named(n:)'], log.rounds['DemoTests/Shelf/named(n:)']), ('failed', [1, 2, 0]))

    def test_a_round_that_failed_fails_the_test_whatever_xcode_says_of_the_whole(self):
        log, nodes = self.swift('iter')
        case = next(c for name, c in xclog.cases(nodes) if name.endswith('named(n:)'))
        case['children'][0]['children'][1]['result'] = 'Failed'
        log.exact(nodes)
        self.assertEqual((log.state['DemoTests/Shelf/named(n:)'], log.rounds['DemoTests/Shelf/named(n:)']), ('failed', [1, 2, 0]))

    def test_skipped_only_if_no_round_passed(self):
        for one, other in (('passed', 'skipped'), ('skipped', 'passed')):
            log = xclog.Log().read(case('UI', 'Alpha', 'testOne', one, 1) + '\n' + case('UI', 'Alpha', 'testOne', other, 1) + '\n')
            self.assertEqual((log.state, log.rounds), ({'UI/Alpha/testOne': 'passed'}, {'UI/Alpha/testOne': [0, 2, 1]}))
        log = xclog.Log().read('✔ Test buy() passed after 0.1 seconds.\n➜ Test buy() skipped.\n')
        self.assertEqual(log.state, {'buy()': 'passed'})
        rounds = [dict(nodeType='Test Plan Configuration', name=r, result=r) for r in ('Passed', 'Skipped')]
        test = dict(nodeType='Test Case', name='buy()', nodeIdentifier='buy()', result='Skipped', children=rounds)
        log.exact([dict(nodeType='Unit test bundle', name='Unit', children=[test])])
        self.assertEqual((log.state, log.rounds), ({'Unit/buy()': 'passed'}, {'Unit/buy()': [0, 2, 1]}))

    def test_an_end_without_a_name_counts_for_one_target_only(self):
        plan = SimpleNamespace(unit=['A', 'B'], ui=[], swift={'A', 'B'}, args=SimpleNamespace(tests=[]), bundle_count=len)
        end = "Test Suite 'Selected tests' passed.\n"
        log = xclog.Log().read(end + '✔ Test holds() passed after 0.1 seconds.\n')
        test = dict(nodeType='Test Case', name='holds()', nodeIdentifier='S/holds()', result='Passed')
        log.exact([dict(nodeType='Unit test bundle', name='A', children=[test])])
        self.assertEqual(xclog.Totals([log]).missing(plan, [log]), ([], ['B']))
        log.read(end)
        self.assertEqual(xclog.Totals([log]).missing(plan, [log]), ([], []))
        log = xclog.Log().read(case('A', 'C', 'testOne', 'passed', 1) + '\n' + end + end)   # its own lines say whose end the first one is
        self.assertEqual(xclog.Totals([log]).missing(plan, [log]), ([], []))

    def test_restart_after_unfinished_only_and_bundles(self):
        log = xclog.Log().read(case('UI', 'Alpha', 'testCrash', 'started') + '\nRestarting after unexpected exit\n' +
                               "Test Suite 'All tests' failed at 2026-01-01.\nExecuted 0 tests, with 0 failures\n")
        self.assertEqual(log.crashed, ['UI/Alpha/testCrash'])
        self.assertIn('crashed', log.errors['UI/Alpha/testCrash'][0])
        self.assertEqual(len(log.ends), 1)
        normal = xclog.Log().read(case('UI', 'Alpha', 'testFail', 'started') + '\n' +
                                  case('UI', 'Alpha', 'testFail', 'failed', 1) + '\nRestarting after unexpected exit\n')
        self.assertEqual(normal.crashed, [])

    def test_split_partial_lines_rest_and_last(self):
        log = xclog.Log()
        first = case('UI', 'Alpha', 'testOne', 'started')
        log.read(first[:20])
        self.assertNotIn('UI/Alpha/testOne', log.state)
        log.read(first[20:] + '\nnext partial')
        self.assertEqual(log.state['UI/Alpha/testOne'], 'started')
        self.assertEqual(log.last, 'next partial')

    def test_why_stop_thresholds(self):
        log = xclog.Log()
        self.assertIsNone(xclog.why_stop(log, 100, 1, 20, 30))
        log.over = True
        self.assertIsNone(xclog.why_stop(log, 29, 1, 20, 30))   # a test may have printed that line
        self.assertEqual(xclog.why_stop(log, 30, 1, 20, 30), ('over', ''))
        log.ends = [None]
        self.assertEqual(xclog.why_stop(log, 0, 1, 20, 30), ('over', ''))
        log = xclog.Log(); log.crashed = ['a', 'b', 'c']
        self.assertEqual(xclog.why_stop(log, 0, 1, 20, 30), ('crashed', 'c'))
        log = xclog.Log(); log.last = 'Wait for app to idle'
        self.assertEqual(xclog.why_stop(log, 20, 1, 20, 30), ('idle', 'the app never went idle for 20 s'))
        log = xclog.Log(); log.test = 'UI/Alpha/testOne'
        self.assertEqual(xclog.why_stop(log, 30, 1, 20, 30), ('silent', 'the test runner said nothing for 30 s'))

    def test_inject_marks_scoped_evidence_and_costs(self):
        log = xclog.Log().read('\n'.join([
            'ios-slim: class UI/Alpha 2',
            case('UI', 'Alpha', 'testOne', 'started'),
            'ios-slim: evidence first screen',
            case('UI', 'Alpha', 'testOne', 'passed', 1),
            'ios-slim: evidence outside a test',
            'ios-slim: class UI/Alpha 1',
            case('UI', 'Alpha', 'testTwo', 'started'),
            'ios-slim: evidence second screen',
            'ios-slim: gave way',
            'costs: all 2 1.5; waits 1 0.5',
            'costs: all 3 2.0; taps 2 0.25; ',
        ]) + '\n')
        self.assertEqual(log.classes, {'UI/Alpha': 2})
        self.assertEqual(log.evidence, {'UI/Alpha/testOne': 'first screen', 'UI/Alpha/testTwo': 'second screen'})
        self.assertTrue(log.gave_way)
        self.assertEqual(log.costs['all'], (5, 3.5))
        self.assertEqual(log.costs['waits'], (1, 0.5))
        self.assertEqual(log.costs['taps'], (2, 0.25))

    def test_an_error_that_swift_draws_into_the_code_is_said_once(self):
        text = ("/A.swift:9:3: error: no member 'x'\n 8 | // error: old\n"
                "   |   `- error: no member 'x'\n10 | \n   | |- error: no member 'x'\n")
        self.assertEqual(xclog.build_errors(text), ["/A.swift:9:3: error: no member 'x'"])

    def test_build_errors_deduplicated_first_seen_and_warnings_ignored(self):
        text = '\n'.join([
            '/tmp/A.swift:1: warning: unused value',
            '/tmp/A.swift:2: error: first',
            'note: noise',
            'fatal error: linker failed',
            '/tmp/A.swift:2: error: first',
            '/tmp/B.swift:9: error: second',
        ])
        expected = ['/tmp/A.swift:2: error: first', 'fatal error: linker failed', '/tmp/B.swift:9: error: second']
        self.assertEqual(xclog.build_errors(text), expected)
