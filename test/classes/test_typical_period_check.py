import pytest
import yaml

from OptiENEA.classes.problem import Problem


def make_problem(folder, *, grid_limit=10, typical=True, check=True,
                 demand=(2, 2, 2, 2, 6, 2), duration=1):
    inputs = folder / 'Input'
    inputs.mkdir(parents=True)
    units = {
        'Demand': {'Type': 'Process', 'Layers': 'Power', 'Power': 'file'},
        'Generator': {'Type': 'Utility', 'Layers': 'Power', 'Max installed power': 10,
                      'Specific CAPEX': 1, 'Lifetime': 1, 'Min size if installed': 1},
        'Grid': {'Type': 'Market', 'Layers': 'Power', 'Max installed power': grid_limit, 'Price': [10]},
    }
    settings = {'Interpreter': 'ampl', 'Solver': 'highs', 'Objective': 'TOTEX',
                'Output variables': ['TOTEX', 'OPEX', 'power']}
    if typical:
        settings['Typical periods'] = {
            'Number of typical periods': 1, 'Hours per period': 2, 'Energy correction': 'none',
            'Extreme periods configuration': [], 'Weights': {},
        }
        if check:
            settings['Typical periods']['Check design'] = True
    general = {'Settings': settings, 'Standard parameters': {
        'Interest rate': 0.1, 'Time step duration': duration,
        'NT': 2 if typical else len(demand), 'Occurrance': 3 if typical else 1,
    }}
    (inputs / 'general.yml').write_text(yaml.safe_dump(general))
    (inputs / 'units.yml').write_text(yaml.safe_dump(units))
    (inputs / 'timeseries_data.csv').write_text(
        'Unit;Demand\nParameter;Power\nLayer;Power\n' +
        ''.join(f'{i};{value}\n' for i, value in enumerate(demand)))
    return Problem('test', problem_folder=folder)


def test_check_keeps_design_and_reschedules_the_original_demand(tmp_path):
    problem = make_problem(tmp_path)
    problem.run()
    check = problem.typical_period_check

    # The medoid misses the peak in the third period. Installing 2 costs 2.2 per year.
    # Covering the peak with purchases then costs another 4 * 10.
    # Free sizing on the full series would instead install 6 and cost only 6.6.
    assert check.solve_result == 'solved'
    assert check.typical_objective == pytest.approx(2.2)
    assert check.full_objective == pytest.approx(42.2)
    assert check.objective_difference == pytest.approx(40)
    assert check.typical_seconds >= 0
    assert check.check_seconds >= 0
    grid = check.output.output_timeseries_full['power', 'Grid', 'Power']
    assert grid.tolist() == pytest.approx([0, 0, 0, 0, 4, 0])
    assert check.output.ampl.get_variable('ips')['Generator'].astatus() == 'fix'
    assert problem.output.output_kpis.loc['TOTEX', 'Value'] == pytest.approx(2.2)
    assert problem.has_typical_periods
    assert problem.raw_general_data['Standard parameters']['Occurrance'] == 3
    assert len(list((tmp_path / 'Results').glob('*.xlsx'))) == 2


def test_check_reports_infeasible_design_without_writing_invalid_results(tmp_path):
    problem = make_problem(tmp_path, grid_limit=1)
    problem.run()
    check = problem.typical_period_check

    assert problem.ampl_problem.solve_result == 'solved'
    assert check.solve_result == 'infeasible'
    assert check.full_objective is None
    assert check.objective_difference is None
    assert check.output is None
    assert len(list((tmp_path / 'Results').glob('*.xlsx'))) == 1


def test_no_check_without_a_solved_design(tmp_path):
    problem = make_problem(tmp_path, demand=(25,) * 6)
    problem.run()

    assert problem.ampl_problem.solve_result == 'infeasible'
    assert problem.typical_period_check is None
    assert not list((tmp_path / 'Results').glob('*.xlsx'))


def test_check_requires_hourly_steps(tmp_path):
    problem = make_problem(tmp_path, duration=2)
    with pytest.raises(ValueError, match='hourly'):
        problem.run()


@pytest.mark.parametrize('typical, expected', [(True, 2.2), (False, 6.6)])
def test_check_is_opt_in(tmp_path, typical, expected):
    problem = make_problem(tmp_path, typical=typical, check=False)
    problem.run()

    assert problem.typical_period_check is None
    assert problem.ampl_problem.get_current_objective().value() == pytest.approx(expected)
    assert len(list((tmp_path / 'Results').glob('*.xlsx'))) == 1
