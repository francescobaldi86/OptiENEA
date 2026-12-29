from OptiENEA.classes.unit import *
from OptiENEA.classes.problem import Problem
import os
from pandas import read_csv
from pytest import fixture, raises

__HERE__ = os.path.dirname(os.path.realpath(__file__))
INTEREST_RATE = 0.07

def test_init_storage_unit_base(problem, battery_info):
    # Tests the creation of a storage unit. It's a battery
    test_storage_unit = StorageUnit('Battery', battery_info, problem)
    assert isinstance(test_storage_unit, StorageUnit)
    assert test_storage_unit.c_rate == 1.0
    assert test_storage_unit.e_rate == 1.5
    assert test_storage_unit.stored_energy_layer == 'StoredElectricity'
    assert test_storage_unit.max_energy == 8000

def test_init_storage_unit_advanced(problem, lhs_info):
    # Tests the creation of a more advanced storage unit, based on hydrogen storage
    test_storage_unit = StorageUnit('LHS', lhs_info, problem)
    assert isinstance(test_storage_unit, StorageUnit)
    assert test_storage_unit.c_rate == 100.0
    assert test_storage_unit.e_rate == 100.0
    assert test_storage_unit.stored_energy_layer == 'LiquidHydrogen'

def test_create_info_charging_unit(problem, lhs_info):
    # Tests the creation of the charging unit of the hydrogen storage
    test_storage_unit = StorageUnit('LHS', lhs_info, problem)
    info = StorageUnit.create_auxiliary_unit_info('LHS', test_storage_unit.info, 'Charging')
    assert info['Name'] == 'HydrogenLiquefactionUnit'
    assert info['Efficiency'] == 0.84
    assert info['Main layer'] == 'Electricity'
    assert info['Layers'] == ['Hydrogen', 'LiquidHydrogen', 'Electricity']


def test_create_info_discharging_unit(problem, lhs_info):
    # Tests the creation of the charging unit of the hydrogen storage
    test_storage_unit = StorageUnit('LHS', lhs_info, problem)
    info = StorageUnit.create_auxiliary_unit_info('LHS', test_storage_unit.info, 'Discharging')
    assert info['Name'] == 'HydrogenRegasificationUnit'
    assert info['Efficiency'] == None
    assert info['Main layer'] == 'LiquidHydrogen'
    assert set(info['Layers']) == set(['LiquidHydrogen', 'Hydrogen'])

def test_create_auxiliary_units(problem, battery_info, lhs_info):
    # Tests the creation of both auxiliary units
    test_storage_unit = StorageUnit('LHS', lhs_info, problem)
    test_charging_unit_info = test_storage_unit.create_auxiliary_unit_info('LHS', lhs_info, 'Charging')
    test_discharging_unit_info = test_storage_unit.create_auxiliary_unit_info('LHS', lhs_info, 'Discharging')
    test_charging_unit = ChargingUnit(test_charging_unit_info['Name'], test_charging_unit_info, problem)
    test_discharging_unit = DischargingUnit(test_discharging_unit_info['Name'], test_discharging_unit_info, problem)
    temp_power = lhs_info['Max energy']*100.0
    assert test_charging_unit.max_installed_power == {'Hydrogen': -temp_power, 'LiquidHydrogen': temp_power, 'Electricity': -temp_power*(1-lhs_info['Charging unit info']['Efficiency'])}
    assert test_charging_unit.name == lhs_info['Charging unit info']['Name']
    assert test_charging_unit.main_layer == 'Electricity'
    assert test_discharging_unit.max_installed_power == {'LiquidHydrogen': -temp_power, 'Hydrogen': temp_power}
    assert test_discharging_unit.name ==lhs_info['Discharging unit info']['Name']
    assert test_discharging_unit.main_layer == 'LiquidHydrogen'

def test_independent_storage_units(problem, battery_info):
    del battery_info['Charging unit info'], battery_info['Discharging unit info']
    problem.raw_unit_data = {
        'GridCharger': {'Type': 'ChargingUnit', 'Storage unit': 'Battery',
                        'Max charging power': 40, 'Efficiency': 0.9, 'Specific variable OPEX': 2},
        'Battery': battery_info,
        'Inverter': {'Type': 'DischargingUnit', 'Storage unit': 'Battery', 'Min size if installed': 3,
                     'Layers': ['Electricity', 'StoredElectricity'], 'Max discharging power': 60}
    }
    problem.read_units_data()
    problem.parameters['TIME_STEP_DURATION'].content = [1]
    problem.parse_sets()
    problem.parse_parameters()

    assert problem.sets['chargingUtilitiesOfStorageUnit'].content['Battery'] == {'GridCharger'}
    assert problem.sets['dischargingUtilitiesOfStorageUnit'].content['Battery'] == {'Inverter'}
    assert problem.sets['unitsWithMinimumSizeIfInstalled'].content == {'Inverter'}
    assert problem.units['GridCharger'].main_layer == 'StoredElectricity'
    assert problem.units['GridCharger'].specific_opex_var == 2
    power = problem.parameters['POWER_MAX']()
    assert power.loc[('GridCharger', 'StoredElectricity'), 'POWER_MAX'] == 36
    assert power.loc[('Inverter', 'StoredElectricity'), 'POWER_MAX'] == -60


def test_multiple_chargers_with_nested_discharger(problem, battery_info):
    del battery_info['Charging unit info']
    battery_info['Stored energy layer'] = 'StoredDC'
    problem.raw_unit_data = {
        'Battery': battery_info,
        'AC': {'Type': 'ChargingUnit', 'Storage unit': 'Battery'},
        'PV': {'Type': 'ChargingUnit', 'Storage unit': 'Battery', 'Layers': 'Solar'}
    }
    problem.read_units_data()

    assert set(problem.units) == {'Battery', 'AC', 'PV', 'BatteryDischarger'}
    assert problem.units['AC'].max_charging_power == 8000
    assert problem.units['PV'].layers == ['Solar', 'StoredDC']
    assert problem.units['BatteryDischarger'].efficiency == 0.96


def test_independent_charger_with_energy_requirement(problem, lhs_info):
    charger = lhs_info.pop('Charging unit info')
    charger.update({'Type': 'ChargingUnit', 'Storage unit': 'LHS'})
    problem.raw_unit_data = {'LHS': lhs_info, 'Liquefier': charger}
    problem.read_units_data()
    problem.parse_parameters()

    assert problem.units['Liquefier'].layers == ['Hydrogen', 'LiquidHydrogen', 'Electricity']
    assert problem.units['Liquefier'].main_layer == 'Electricity'
    assert problem.parameters['POWER_MAX']().index.is_unique


def test_repeated_storage_layer_is_invalid(problem, battery_info):
    del battery_info['Charging unit info']
    problem.raw_unit_data = {
        'Battery': battery_info,
        'GridCharger': {'Type': 'ChargingUnit', 'Storage unit': 'Battery', 'Layers': 'StoredElectricity'}
    }
    with raises(ValueError, match='GridCharger'):
        problem.read_units_data()


def test_unknown_storage_reference(problem):
    problem.raw_unit_data = {'GridCharger': {'Type': 'ChargingUnit', 'Storage unit': 'Missing'}}
    with raises(ValueError, match='GridCharger.*Missing'):
        problem.read_units_data()


def test_nested_unit_cannot_overwrite_an_existing_unit(problem, battery_info):
    problem.raw_unit_data = {
        'Battery': battery_info,
        'BatteryCharger': {'Type': 'ChargingUnit', 'Storage unit': 'Battery'}
    }
    with raises(ValueError, match='BatteryCharger'):
        problem.read_units_data()


@fixture
def problem():
    problem = Problem('')
    problem.interest_rate = INTEREST_RATE
    problem.raw_timeseries_data = read_csv(os.path.join(__HERE__,"..","..","DATA","test_unit","test_utility_tsdata.csv"), sep=";", index_col=0, header=[0,1,2])
    return problem

@fixture
def battery_info():
    return {'Type': 'StorageUnit', 'Specific CAPEX': 140, 'Lifetime': 25, 'Layers': ['Electricity'], 'Main layer': 'Electricity',
                      'C-rate': 1.0, 'E-rate': 1.5, 'Max energy': 8000, 
                      'Charging unit info': {'Efficiency': 0.94}, 
                      'Discharging unit info': {'Efficiency': 0.96}}

@fixture
def lhs_info():
    return {'Type': 'StorageUnit', 'Specific CAPEX': 40, 'Lifetime': 25, 'Layers': ['Hydrogen'], 'Main layer': 'Hydrogen',
                      'Max energy': 8000, 'Stored energy layer': 'LiquidHydrogen', 
                      'Charging unit info': {'Name': 'HydrogenLiquefactionUnit', 'Efficiency': 0.84, 'Main layer': 'Electricity', 'Energy requirement layer': 'Electricity'}, 
                      'Discharging unit info': {'Name': 'HydrogenRegasificationUnit'}}
