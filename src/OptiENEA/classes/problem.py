# -*- coding: utf-8 -*-
"""
Created on Mon Sep 16 10:33:51 2019

@author: Francesco Baldi

This file describes the classes of the OptiENEA tool

"""
import os, sys
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from OptiENEA.classes.unit import *
from OptiENEA.classes.set import Set
from OptiENEA.classes.variable import Variable
from OptiENEA.classes.objective_function import ObjectiveFunction
from OptiENEA.classes.parameter import Parameter
from OptiENEA.classes.layer import Layer
from OptiENEA.classes.amplpy import AmplProblem
from OptiENEA.classes.output import OptimizationOutput
from OptiENEA.classes.typical_periods import *
from typing import Optional, Sequence, Union
from OptiENEA.helpers.helpers import validate_project_structure, set_in_path, key_dotted_to_tuple


@dataclass
class TypicalPeriodCheck:
      """Performance of a typical-period design with dispatch optimized over the original series."""

      solve_result: str
      typical_objective: float
      full_objective: float | None
      typical_seconds: float
      check_seconds: float
      output: OptimizationOutput | None

      @property
      def objective_difference(self) -> float | None:
            if self.full_objective is not None:
                  return self.full_objective - self.typical_objective
            return None


class Problem:
      name: str
      problem_folder: str
      temp_folder: str
      input_folder: str
      results_folder: str
      units: dict[Unit] | None
      sets: dict[Set] | None
      parameters: dict
      layers: set[Layer] | None
      raw_unit_data: dict | None
      raw_general_data : dict | None
      objective: ObjectiveFunction | None
      ampl_problem: AmplProblem
      has_typical_periods: bool
      interpreter: str
      solver: str
      interest_rate: float
      simulation_horizon: int
      ampl_parameters : dict
      units_filename: str
      general_filename: str
      timeseriesdata_filename: str
      use_opex_fix: bool
      use_opex_variable: bool

      # Initialization function
      def __init__(self, name: str, problem_folder = None, temp_folder = None, input_folder = None, results_folder = None, units_filename: str = None, general_filename: str = None, timeseriesdata_filename: str = None):
            """
            :param: problem_folder        the folder where the main content of the problem is (data, results, etc)
            :param: temp_folder           the temporary folder where temporary data is saved. Useful to specify if problem_folder is on cloud and many simulations are expected
            """
            self.name = name
            self.problem_folder = problem_folder or Path(sys.argv[0]).resolve().parent
            self.temp_folder = temp_folder or os.path.join(self.problem_folder, 'Temporary files')
            self.input_folder = input_folder or os.path.join(self.problem_folder, 'Input')
            self.results_folder = results_folder or os.path.join(self.problem_folder, 'Results')
            self.units = {}
            self.sets = Set.create_empty_sets()
            self.parameters = Parameter.create_empty_parameters()
            self.layers = set()
            self.interpreter = 'ampl'
            self.solver = 'highs'
            # Addiing ampl parameters
            self.interest_rate = 0.06
            self.simulation_horizon = 8760
            self.raw_timeseries_data = pd.DataFrame()
            self.raw_general_data = {}
            self.raw_unit_data = {}
            self.additional_constraints_data = {}
            self.has_typical_periods = False
            self.typical_period_check: TypicalPeriodCheck | None = None
            self.use_opex_fix = False
            self.use_opex_variable = False
            self.units_filename = units_filename if units_filename is not None else 'units.yml'
            self.general_filename = general_filename if general_filename is not None else 'general.yml'
            self.timeseriesdata_filename = timeseriesdata_filename if timeseriesdata_filename is not None else 'timeseries_data.csv'

      def load_problem_data():
            """
            This is basically creating the problem and loading all the data but not running it
            """

      def run(self):
            """
            Build and solve the model, then write the requested output.

            Set "Check design: true" under Settings -> Typical periods in general.yml
            to check the installed capacities on the original hourly series. After a
            successful first solve, typical_period_check holds the second solve status,
            elapsed times and, if solved, the full-series output and objective difference
            (full minus typical). The two runs write separate workbooks.
            """
            start = perf_counter()
            self.typical_period_check = None
            validate_project_structure(self.problem_folder, self.units_filename, self.general_filename)
            self.create_folders()  # Creates the project folders
            self.read_problem_data()  # Reads problem general data and data about units
            options = self.raw_general_data['Settings'].get('Typical periods', {})
            full = self._full_series_problem() if options.get('Check design') is True else None
            self._build_model()
            self.export_ampl_model()
            self.solve_ampl_problem()
            if full is not None and self.ampl_problem.solve_result != 'solved':
                  return
            self.process_output()
            if full is not None:
                  self.typical_period_check = self._check_design(full, perf_counter() - start)

      def _build_model(self, run_name=None):
            self.read_problem_parameters()
            self.generate_typical_periods()  # If needed, generates the data about the typical periods
            self.set_occurrance()
            self.read_units_data()  # Uses the problem data read before and saves them in the appropriate format
            self.parse_sets()
            self.parse_parameters()
            self.create_ampl_model(run_name=run_name)

      def _full_series_problem(self) -> 'Problem':
            # Take the inputs before read_units_data adds defaults and storage auxiliaries.
            full = Problem(self.name, problem_folder=self.problem_folder, temp_folder=self.temp_folder,
                           input_folder=self.input_folder, results_folder=self.results_folder)
            full.raw_general_data = deepcopy(self.raw_general_data)
            full.raw_unit_data = deepcopy(self.raw_unit_data)
            full.additional_constraints_data = deepcopy(self.additional_constraints_data)
            full.raw_timeseries_data = self.raw_timeseries_data.reset_index(drop=True)
            del full.raw_general_data['Settings']['Typical periods']
            parameters = full.raw_general_data['Standard parameters']
            if parameters['Time step duration'] != 1:
                  raise ValueError('Checking a typical-period design requires hourly time steps')
            parameters['NT'] = len(full.raw_timeseries_data)
            parameters['Occurrance'] = 1
            return full

      def _check_design(self, full: 'Problem', typical_seconds: float) -> TypicalPeriodCheck:
            start = perf_counter()
            full._build_model(run_name=self.run_name + ' full series')
            # Keep investment decisions, leaving dispatch and storage levels free to change.
            for name, present in (('size', self.ampl_problem.has_capex),
                                  ('ips', self.ampl_problem.has_units_with_minimum_size_if_installed)):
                  if present:
                        target = full.ampl_problem.get_variable(name)
                        for index, instance in self.ampl_problem.get_variable(name).instances():
                              target[index].fix(instance.value())
            full.export_ampl_model()
            full.solve_ampl_problem()
            result = full.ampl_problem.solve_result
            objective = None
            if result == 'solved':
                  objective = full.ampl_problem.get_current_objective().value()
                  full.process_output()
            else:
                  full.ampl_problem.close()
            return TypicalPeriodCheck(
                  solve_result=result,
                  typical_objective=self.ampl_problem.get_current_objective().value(),
                  full_objective=objective,
                  typical_seconds=typical_seconds,
                  check_seconds=perf_counter() - start,
                  output=full.output if result == 'solved' else None,
            )

      def create_folders(self):
            """
            Creates the project folders
            """
            if not os.path.exists(self.temp_folder):
                  os.mkdir(self.temp_folder)
            if not os.path.exists(self.results_folder):
                  os.mkdir(self.results_folder)

      def read_problem_data(self):
            """
            Reads the problem data. 
            They MUST be stored in the problem folder with the names:
                  - 'units.yml' for data related to problem units
                  - 'general.yml' for general data about the problem
            """
            with open(os.path.join(self.input_folder, self.units_filename), 'r') as stream:
                  self.raw_unit_data = yaml.safe_load(stream)
            with open(os.path.join(self.input_folder, self.general_filename), 'r') as stream:
                  self.raw_general_data = yaml.safe_load(stream)
            if 'constraints.yml' in os.listdir(self.input_folder):
                  with open(os.path.join(self.input_folder, 'constraints.yml'), 'r') as stream:
                        self.additional_constraints_data = yaml.safe_load(stream)
            if self.timeseriesdata_filename in os.listdir(self.input_folder):
                  self.raw_timeseries_data = pd.read_csv(
                        os.path.join(self.input_folder, self.timeseriesdata_filename), 
                        header = [0,1,2], 
                        index_col = 0, 
                        sep = ";")


      def update_problem_data(self, type: str, path: tuple, value: float):
            """
            This method is used to update raw problem data before they are parsed
            :param: path   A tuple containing the "path" to a specific parameter value
            :param: value  A float, the value we want to set
            """
            match type:
                  case 'general':
                        self.raw_general_data = set_in_path(self.raw_general_data, path, value)
                  case 'units':
                        self.raw_unit_data = set_in_path(self.raw_unit_data, path, value)

      def read_problem_parameters(self):
            # Reads the problem's general data into the deidcated structure
            self.interpreter = self.raw_general_data['Settings']['Interpreter']
            self.solver = self.raw_general_data['Settings']['Solver']
            if 'Solver options' in self.raw_general_data['Settings']:
                  self.solver_options = self.raw_general_data['Settings']['Solver options']
            # Addiing ampl parameters
            self.interest_rate = self.raw_general_data['Standard parameters']['Interest rate']
            self.simulation_horizon: int = self.raw_general_data['Standard parameters']['NT']
            # Reading time step duration
            if isinstance(self.raw_general_data['Standard parameters']['Time step duration'], float | int):
                  self.parameters["TIME_STEP_DURATION"].content = [self.raw_general_data['Standard parameters']['Time step duration']]
            elif self.raw_general_data['Standard parameters']['Time step duration'] == 'file':
                  self.parameters["TIME_STEP_DURATION"] = Parameter("TIME_STEP_DURATION", ['timeSteps'])
                  self.parameters["TIME_STEP_DURATION"].content = self.raw_timeseries_data[('Time step duration',"-","-")]
            else:
                 raise ValueError(f'The value of the Time step duration setting should either be a number or the string "file". {self.raw_general_data["Standard parameters"]["Time step duration"]} was provided')
            if 'Tax deduction' in self.raw_general_data['Standard parameters'].keys():
                  self.parameters["TAX_DEDUCTION"].content = self.raw_general_data['Standard parameters']['Tax deduction']
            if 'Years for tax deduction' in self.raw_general_data['Standard parameters'].keys():
                  self.parameters["YEARS_FOR_TAX_DEDUCTION"].content = self.raw_general_data['Standard parameters']['Years for tax deduction']
            # self.output_variables = [x.strip() for x in self.raw_general_data['Settings']['Output variables'].split(',')]
            self.output_variables = Variable.load_variables_indexing_data(self.raw_general_data['Settings']['Output variables'])
            # Checking if problem has typical periods
            self.has_typical_periods = True if 'Typical periods' in self.raw_general_data['Settings'].keys() else False
            if 'Use fix OPEX' in self.raw_general_data['Settings']:
                  self.use_opex_fix = self.raw_general_data['Settings']['Use fix OPEX']
            if 'Use variable OPEX' in self.raw_general_data['Settings']:
                  self.use_opex_variable = self.raw_general_data['Settings']['Use variable OPEX']
            self.objective = ObjectiveFunction(self.raw_general_data['Settings']['Objective'])

      def generate_typical_periods(self):
            if self.has_typical_periods == False:
                  self.typical_periods = None
            else:
                  tp_param = self.raw_general_data['Settings']['Typical periods']
                  tp_builder = TypicalPeriodBuilder(
                        FeatureConfig(
                              include_shape = True,
                              include_level_mean = True,
                              include_level_max = True,
                              var_weights = tp_param['Weights'] if tp_param['Weights'] is not None else {},
                              standardize=True),
                        TypicalPeriodConfig(
                              K = tp_param['Number of typical periods'] if 'Number of typical periods' in tp_param else 4,
                              hours_per_period = tp_param['Hours per period'] if 'Hours per period' in tp_param.keys() else 24,
                              energy_correction = tp_param['Energy correction'] if 'Energy correction' in tp_param.keys() else 'global',
                              extreme_weight_mode = tp_param['Extreme weight mode'] if 'Extreme weight mode' in tp_param.keys() else 'deduct',
                              extreme_selector = Problem.read_extreme_selector_data(tp_param['Extreme periods configuration']),
                              random_state=1))
                  print('Building typical periods...', end=' ')
                  self.typical_periods = tp_builder.build(self.raw_timeseries_data)
                  print('Done')
                  self.typical_periods.to_yaml(path = os.path.join(self.temp_folder, 'typical_periods_data.yml'))
      
      @staticmethod
      def read_extreme_selector_data(tp_param_extreme):
            config = []
            if tp_param_extreme:
                  for extreme_config in tp_param_extreme:
                        var_name = key_dotted_to_tuple(extreme_config['Variable'])
                        match extreme_config['Type']:
                              case 'peak':
                                    config.append(extreme_peak(var_name, take = 1))
                              case 'min_sum':
                                    config.append(extreme_min_sum(var_name, take = 1))
                              case 'max_sum':
                                    config.append(extreme_max_sum(var_name, take = 1))
                              case 'netload_peak':
                                    config.append(extreme_netload_peak(var_name, take = 1))
            return ExtremeSelector(config)
      
      def set_occurrance(self):
            if self.has_typical_periods == False:
                  self.parameters["OCCURRANCE"].content = self.raw_general_data['Standard parameters']['Occurrance']
            else:
                  self.tp_timeseries_data = self.typical_periods.to_ampl_params()
                  self.parameters['OCCURRANCE'] = Parameter('OCCURRANCE', ['typicalPeriods'])
                  self.parameters['OCCURRANCE'].content['typicalPeriods'] = np.arange(self.typical_periods.K)
                  self.parameters['OCCURRANCE'].content['OCCURRANCE'] = np.array(self.typical_periods.weights, dtype=np.int32)
                  self.parameters['OCCURRANCE'].content.set_index('typicalPeriods', inplace = True)


      
      def read_units_data(self):
            """
            Processes the problem data read by read_problem_data (which is basically a multi-level dictionary)
            Units and general are read separately
            """            
            # Processing units data
            # first we parse Storage Units, so to add the corresponding charging and discharging units to the list
            auxiliary_units = {}
            for unit_name, unit_info in self.raw_unit_data.items():
                  if unit_info['Type'] == 'StorageUnit':
                        charging_unit_info = StorageUnit.create_auxiliary_unit_info(unit_name, unit_info, 'Charging')
                        discharging_unit_info = StorageUnit.create_auxiliary_unit_info(unit_name, unit_info, 'Discharging')
                        auxiliary_units.update({charging_unit_info['Name']: charging_unit_info})
                        auxiliary_units.update({discharging_unit_info['Name']: discharging_unit_info})
            self.raw_unit_data.update(auxiliary_units)
            for unit_name, unit_info in self.raw_unit_data.items():
                  new_unit = self.load_unit(unit_name, unit_info)  # Create the new unit
                  self.units[unit_name] = new_unit
                  self.layers = self.layers.union(new_unit.parse_layers())
      

      def load_unit(self, name: str, info: dict):
            match info['Type']:
                  case 'Process' | 'Process (producer)' | 'Process (demand)':
                        return Process(name, info, self)
                  case 'Utility':
                        return StandardUtility(name, info, self)
                  case 'StorageUnit':
                        return StorageUnit(name, info, self)
                  case 'Market' | 'SellingMarket' | 'PurchaseMarket':
                        return Market(name, info, self)
                  case 'ChargingUnit': 
                        return ChargingUnit(name, info, self)
                  case 'DischargingUnit':
                        return DischargingUnit(name, info, self)   
            

      def parse_sets(self):
            # NOTE: The append method is a method of the class "Set"
            if not self.has_typical_periods:
                  if len(self.parameters["TIME_STEP_DURATION"].content) == 1:
                        self.sets['timeSteps'].content.update([int(x) for x in range(0, int(self.simulation_horizon), int(self.parameters['TIME_STEP_DURATION']()[0]))])
                  else:
                        self.sets['timeSteps'].content.update([int(x) for x in range(0, len(self.parameters['TIME_STEP_DURATION'].content))])
            else:
                  self.sets['typicalPeriods'].content.update([int(x) for x in range(self.typical_periods.K)])
                  for tp in range(self.typical_periods.K):
                        for ts in range(self.typical_periods.L):
                              self.sets['timeStepsOfPeriod'].append(ts, tp)
            for layer in self.layers:
                  self.sets['layers'].append(layer.name)
            for unit_name, unit in self.units.items():
                  for layer in unit.layers:
                        self.sets['layersOfUnit'].append(layer, unit_name)
                  self.sets['mainLayerOfUnit'].append(unit.main_layer, unit_name)
                  if isinstance(unit, Process):
                        self.sets['processes'].append(unit_name)
                  if isinstance(unit, StandardUtility):
                        self.sets['standardUtilities'].append(unit_name)
                        if unit.has_minimum_size_if_installed:
                              self.sets['unitsWithMinimumSizeIfInstalled'].append(unit_name)
                        if unit.can_only_be_operated_on_off:
                              self.sets['unitsOnOff'].append(unit_name)
                        if unit.eligible_for_tax_deduction:
                              self.sets['unitsEligibleForTaxDeduction'].append(unit_name)
                  if isinstance(unit, StorageUnit):
                        self.sets['storageUnits'].append(unit_name)
                  if isinstance(unit, ChargingUnit):
                        self.sets['chargingUtilitiesOfStorageUnit'].append(unit_name, unit.storage_unit)
                        self.sets['standardUtilities'].append(unit_name)
                  if isinstance(unit, DischargingUnit):
                        self.sets['dischargingUtilitiesOfStorageUnit'].append(unit_name, unit.storage_unit)
                        self.sets['standardUtilities'].append(unit_name)
                  if isinstance(unit, Market):
                        self.sets['markets'].append(unit_name)


      def parse_parameters(self):
        # Parses data for the parameters
            if not self.has_typical_periods:
                  time_steps = np.arange(len(self.raw_timeseries_data.index))
            else:
                  typical_periods = np.repeat(np.arange(self.typical_periods.K), self.typical_periods.L)
                  time_steps = np.tile(np.arange(self.typical_periods.L), self.typical_periods.K)
            for unit_name, unit in self.units.items():
                  if isinstance(unit, Process):
                        for layer in unit.layers:
                              if isinstance(unit.power[layer], pd.Series):
                                    temp = pd.DataFrame(index = unit.power[layer].index)
                              else:
                                    temp = pd.DataFrame(index = [x for x in range(self.simulation_horizon)])
                              temp.loc[:, 'processes'] = unit_name      
                              temp.loc[:, 'layersOfUnit'] = layer
                              if not self.has_typical_periods:
                                    temp.loc[:, 'timeSteps'] = time_steps
                              else:
                                    temp.loc[:, 'typicalDays'] = typical_periods
                                    temp.loc[:, 'timeStepsOfPeriod'] = time_steps
                              temp.loc[:, 'POWER'] = unit.power[layer]
                              self.parameters['POWER'].list_content.append(temp)
                  elif isinstance(unit, Utility):
                        self.parameters['SPECIFIC_INVESTMENT_COST_ANNUALIZED'].list_content.append({'utilities': unit_name, 'SPECIFIC_INVESTMENT_COST_ANNUALIZED': unit.specific_annualized_capex})
                        self.parameters['SPECIFIC_INVESTMENT_COST'].list_content.append({'utilities': unit_name, 'SPECIFIC_INVESTMENT_COST': unit.specific_capex})
                        self.parameters['SPECIFIC_OPEX_FIX'].list_content.append({'utilities': unit_name, 'SPECIFIC_OPEX_FIX': unit.specific_capex * unit.specific_opex_fix})
                        self.parameters['SPECIFIC_OPEX_VAR'].list_content.append({'utilities': unit_name, 'SPECIFIC_OPEX_VAR': unit.specific_opex_var})
                        if unit.has_minimum_installed_power:
                              self.parameters['POWER_MIN'].list_content.append({'utilities': unit_name, 'POWER_MIN': unit.minimum_installed_power})
                        if unit.has_minimum_size_if_installed:
                              self.parameters['SIZE_MIN_IF_INSTALLED'].list_content.append({'unitsWithMinimumSizeIfInstalled': unit_name, 'SIZE_MIN_IF_INSTALLED': unit.minimum_size_if_installed})
                        if isinstance(unit, StorageUnit):
                              self.parameters['ENERGY_MAX'].list_content.append({'storageUnits': unit_name, 'ENERGY_MAX': unit.max_energy})
                              self.parameters['CRATE'].list_content.append({'storageUnits': unit_name, 'CRATE': unit.c_rate})
                              self.parameters['ERATE'].list_content.append({'storageUnits': unit_name, 'ERATE': unit.e_rate})
                              self.parameters['STORAGE_LOSSES'].list_content.append({'storageUnits': unit_name, 'STORAGE_LOSSES': unit.daily_storage_loss_perc/100/24})  # Original value is provided in percentage per day, converted to energy per hour
                        else:
                              for layer in unit.layers:
                                    self.parameters['POWER_MAX'].list_content.append({'nonStorageUtilities': unit_name, 'layersOfUnit': layer, 'POWER_MAX': unit.max_installed_power[layer]})
                                    if unit.time_dependent_capacity_factor[layer] is not None:
                                          temp = pd.DataFrame(index = unit.time_dependent_capacity_factor[layer].index)
                                          temp.loc[:, 'nonStorageUtilities'] = unit_name
                                          temp.loc[:, 'layersOfUnit'] = layer
                                          if not self.has_typical_periods:
                                                temp.loc[:, 'timeSteps'] = time_steps
                                          else:
                                                temp.loc[:, 'typicalDays'] = typical_periods
                                                temp.loc[:, 'timeStepsOfPeriod'] = time_steps
                                          temp.loc[:, 'POWER_MAX_REL'] = unit.time_dependent_capacity_factor[layer]
                                          self.parameters['POWER_MAX_REL'].list_content.append(temp)
                              if isinstance(unit, Market):
                                    self.parameters['AVERAGE_ENERGY_PRICE'].list_content.append({'markets': unit_name, 'layersOfUnit': layer, 'AVERAGE_ENERGY_PRICE': unit.energy_price[layer]})
                                    self.parameters['AVERAGE_EMISSION_FACTOR'].list_content.append({'markets': unit_name, 'layersOfUnit': layer, 'AVERAGE_EMISSION_FACTOR': unit.emission_factor[layer]})
                                    if unit.energy_price_variation[layer] is not None:
                                          temp = pd.DataFrame(index = unit.energy_price_variation[layer].index)
                                          temp.loc[:, 'markets'] = unit_name
                                          temp.loc[:, 'layersOfUnit'] = layer
                                          if not self.has_typical_periods:
                                                temp.loc[:, 'timeSteps'] = time_steps
                                          else:
                                                temp.loc[:, 'typicalDays'] = typical_periods
                                                temp.loc[:, 'timeStepsOfPeriod'] = time_steps
                                          temp.loc[:, 'ENERGY_PRICE_VARIATION'] = unit.energy_price_variation[layer]
                                          self.parameters['ENERGY_PRICE_VARIATION'].list_content.append(temp)
                                    if unit.emission_factor_variation[layer] is not None:
                                          temp = pd.DataFrame(index = unit.emission_factor_variation[layer].index)
                                          temp.loc[:, 'markets'] = unit_name
                                          temp.loc[:, 'layersOfUnit'] = layer
                                          if not self.has_typical_periods:
                                                temp.loc[:, 'timeSteps'] = time_steps
                                          else:
                                                temp.loc[:, 'typicalDays'] = typical_periods
                                                temp.loc[:, 'timeStepsOfPeriod'] = time_steps
                                          temp.loc[:, 'EMISSION_FACTOR_VARIATION'] = unit.emission_factor_variation[layer]
                                          self.parameters['EMISSION_FACTOR_VARIATION'].list_content.append(temp)
                  else:
                        raise TypeError(f'Unit {unit_name} has wrong unit type: should be either Process, Utility, StorageUnit or Market')
            # Adding parameters defined in additional constraints      
            for constraint_name, constraint_info in self.additional_constraints_data.items():
                  self.parameters[constraint_info['parameter name']] = Parameter(constraint_info['parameter name'], None)
                  self.parameters[constraint_info['parameter name']].content = constraint_info['parameter value']
                  if 'activation parameter name' in constraint_info.keys():
                        self.parameters[constraint_info['activation parameter name']] = Parameter(constraint_info['activation parameter name'], None)
                        self.parameters[constraint_info['activation parameter name']].content = 1
            # Finally doing the conversion from lists to Dataframes
            for param_name, parameter in self.parameters.items():
                  if parameter.indexing_level > 0 and parameter.list_content != []:
                        if param_name in {'ENERGY_PRICE_VARIATION', 'POWER_MAX_REL', 'POWER', 'EMISSION_FACTOR_VARIATION'}:
                              parameter.content = pd.concat(parameter.list_content)
                        else:
                              parameter.content = pd.DataFrame(parameter.list_content)
                        parameter.content = parameter.content.assign(**{param_name: parameter.content[param_name].astype(float)})  # Sets all parameter values to float, so to avoid data type issuse when re-setting the parameter value
                        parameter.content = parameter.content.set_index([x for x in parameter.content.columns if x != param_name])
                        parameter.content.sort_index(inplace=True)  # Sort the MultiIndex before slicing
                        # Set parameter content length to be consistent with the horizon
                        if 'timeSteps' in parameter.content.index.names:
                              idx = pd.IndexSlice
                              parameter.content = parameter.content.loc[idx[:, :, :self.simulation_horizon-1], :]

      def update_problem_parameters(self, name, indexing, value):
            """
            Updates a problem parameter that has already been loaded, based on a "path" object
            :param: name      The name of the parameter that we want to update
            :param: indexing  The index of the value that we want to update
            :param: value     The new value of the parameter 
            """
            if isinstance(self.parameters[name].content, float | int):
                  self.parameters[name].content = value
            elif isinstance(self.parameters[name].content, pd.DataFrame):
                  if self.parameters[name].content.empty:
                        self.parameters[name].content = self.parameters[name].content.set_index(list(self.parameters[name].content.columns[:-1]))     
                  if len(indexing) == 1:
                        indexing = indexing[0]
                  self.parameters[name].content.sort_index(inplace=True)
                  self.parameters[name].content.loc[indexing, name] = value

      def fix_problem_variable(self, variable_name, indexing, value):
            """
            This function is used to provide to the problem info that is used with the "fix" command. 
            The idea is that the user can provide a dictionary with the name of the variable and the value that it should take.
            Note that the input "indexing" will be in the form of a list, so it should be converted to a string with the correct format.
            """
            self.ampl_problem.fix_problem_variable(variable_name, ','.join([f'"{x}"' for x in indexing]), value)
      
      def create_ampl_model(self, run_name: str | None = None):
            """
            Create the AMPL model and data files for the current problem instance.

            Parameters
            ----------
            run_name : str | None, optional
                Optional name used to create a dedicated temporary folder for this run.
            """
            # Based on the available information, create the mod file
            self.ampl_problem = AmplProblem(self)
            self.run_name = run_name if run_name else f'{self.name} run {datetime.now().strftime("%Y-%m-%d %H:%M").replace(":", ".")}'
            self.ampl_problem.temp_folder = os.path.join(self.temp_folder, self.run_name)
            os.mkdir(self.ampl_problem.temp_folder)
            self.ampl_problem.parse_problem_settings()
            self.ampl_problem.write_mod_file()
            self.ampl_problem.write_sets_to_amplpy()
            self.ampl_problem.write_parameters_to_amplpy()
      
      def export_ampl_model(self):
            self.ampl_problem.export_model(os.path.join(self.ampl_problem.temp_folder, 'modfile.mod'))
            self.ampl_problem.export_data(os.path.join(self.ampl_problem.temp_folder, 'datfile.dat'))
      
      def solve_ampl_problem(self):
            """
            Calls the required routine to solve the ampl problem
            """
            self.ampl_problem.set_option("solver", self.solver)
            if getattr(self, "solver_options", None) is not None:
                  self.ampl_problem.set_option("highs_options", " ".join(f"{k}={v}" for k, v in self.solver_options.items()))
                  print("updated:   ", self.ampl_problem.get_option("highs_options"))
            self.ampl_problem.solve()
            print(self.ampl_problem.solve_result)

      def set_objective_function(self):
            # Sets the objective function
            if isinstance(self.problem_data.objective, str):
                  self.objective = ObjectiveFunction(self.problem_data.objective)
            elif isinstance(self.problem_data.objective, dict):
                  for key, info in self.problem_data.objective.items():
                        self.objective = ObjectiveFunction(key, info)

      
      def process_output(self):
            if not self.has_typical_periods:
                  self.output = OptimizationOutput(self.ampl_problem, self.output_variables, self.results_folder)
            else:
                  self.output = OptimizationOutput(self.ampl_problem, self.output_variables, self.results_folder, self.typical_periods)
            self.output.generate_output_structures()
            self.output.save_output_to_excel(self.run_name)




    
            
