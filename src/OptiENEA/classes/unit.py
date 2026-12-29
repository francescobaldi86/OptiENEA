from OptiENEA.classes.layer import Layer
from OptiENEA.helpers.helpers import safe_to_list, key_tuple_to_dotted
import pandas as pd
import numpy as np
import os, yaml, numbers

with open(f'{os.path.dirname(os.path.realpath(__file__))}\\..\\lib\\units_default_values.yml') as stream:
    UNITS_DEFAULT_DATA = yaml.safe_load(stream)


class Unit:
    """
    Units are the basic obejct in OptiENEA. Every unit has a number of attributes
    """
    name: str
    layers: list
    main_layer: str
    info: dict
    ts_data: pd.DataFrame | None
    
    def __init__(self, name:str, info: dict, problem):
        # Assigning attribute values based on input
        self.name = name
        self.layers = info['Layers'] if isinstance(info['Layers'], list) else [info['Layers']]
        self.main_layer = info['Main layer'] if 'Main layer' in info.keys() else None
        # Checks that the main layer is one of the layers
        self.info = info
        self.problem = problem
        self.check_main_layer()
        self.convert_time_series_data()

    def convert_time_series_data(self):
        if not self.problem.has_typical_periods:
            if self.name in self.problem.raw_timeseries_data.columns:
                self.ts_data = pd.DataFrame(index = [x for x in range(len(self.problem.raw_timeseries_data.index))])
                self.ts_data['timeSteps'] = [x for x in range(len(self.problem.raw_timeseries_data.index))]
                for col in self.problem.raw_timeseries_data.columns:
                    if col[0] == self.name:
                        self.ts_data[key_tuple_to_dotted(col)] = self.problem.raw_timeseries_data[col]
            else:
                self.ts_data = None
        else:
            if self.name in self.problem.raw_timeseries_data.columns:
                self.ts_data = pd.DataFrame(index = [x for x in range(self.problem.typical_periods.K * self.problem.typical_periods.L)])
                self.ts_data['typicalPeriods'] = np.repeat(np.arange(self.problem.typical_periods.K), self.problem.typical_periods.L)
                self.ts_data['timeSteps'] = np.tile(np.arange(self.problem.typical_periods.L), self.problem.typical_periods.K)
                for var_name, profile in self.problem.typical_periods.profiles.items():
                    if var_name[0] == self.name:
                        self.ts_data[key_tuple_to_dotted(var_name)] = np.reshape(profile, -1)
            else:
                self.ts_data = None
    
    def check_default_values(self, unit_type):
        # Assigns default values for the specific unit type to the related fields
        data = UNITS_DEFAULT_DATA[unit_type]
        for attribute_name, default_value in data.items():
            if attribute_name not in self.info.keys():
                self.info[attribute_name] = default_value
            elif self.info[attribute_name] == None:
                self.info[attribute_name] = default_value
            else:
                pass

    def check_main_layer(self):
        # Checks that the main layer is one of the layers
        if self.main_layer:  # If an input value for the "main layer" field was provided, we make sure that it is also one of the layers
            if self.main_layer not in self.layers:
                raise NameError(f"The main layer provided for unit {self.name} is {self.main_layer} and it is not one of the unit's layers {self.layers}. Please fix this!")
        else:
            if len(self.layers) > 1:
                Warning(f"The main layer for unit {self.name} was not provided. The first layer in the list {self.layers[0]} was used as main layer")
            self.main_layer = self.layers[0]

    def parse_layers(self):
        # This method parses the unit's layers and assigns them to a set of "Layer" objects
        output = set()
        for layer_name in self.layers:
            output.add(Layer(name = layer_name))
        return output
    
    def check_time_dependent_values(self, info, attribute_name: str):
        output = {}
        if isinstance(info[attribute_name], float|int):  # One single value is acceptable only if the process only has one layer
            if len(self.layers) > 1:
                raise ValueError(f'Only one value was provided for the input of process {self.name}, \
                                 while based on the unit layers {len(self.layers)} were required')
            else:
                output[self.layers[0]] = [info[attribute_name]]
        elif isinstance(info[attribute_name], list):  # If the Power field is a list of values, we interpret them as the fixed power values for each layer
            if len(self.layers) != len(info[attribute_name]):
                raise ValueError(f'Only {len(info[attribute_name])} values were provided for the input of process {self.name}, \
                                 while based on the unit layers {len(self.layers)} were required')
            else:
                for id, layer in enumerate(self.layers):
                    output[layer] = [info[attribute_name][id]]
        elif isinstance(info[attribute_name], str):  # We can also provide a string, it will be interpreted later. If it is 'file' we read the file based on a standard naming
            output = info[attribute_name]
        return output

    def read_variable_input(self, input_name: str, attribute_name: str):
        setattr(self, attribute_name, {l: 0.0 for l in self.layers})
        setattr(self, f'{attribute_name}_variation', {l: None for l in self.layers})
        setattr(self, f'has_time_dependent_{attribute_name}s', {l: False for l in self.layers})
        variable_reference_value = getattr(self, attribute_name)
        variable_time_series = getattr(self, f'{attribute_name}_variation')
        variable_has_time_series = getattr(self, f'has_time_dependent_{attribute_name}s')
        if self.ts_data is not None:
            for layer in self.layers:
                if f'{self.name}:{input_name} variation:{layer}' in self.ts_data.columns or f'{self.name}:{input_name}:{layer}' in self.ts_data.columns:
                    variable_has_time_series[layer] = True
        for id, layer in enumerate(self.layers):
            if variable_has_time_series[layer] == False:
                variable_reference_value[layer] = self.info[input_name][id]
            else:
                if input_name not in self.info.keys():
                    variable_reference_value[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}'].mean()
                    variable_time_series[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}']/variable_reference_value[layer]
                elif isinstance(self.info[input_name][id], float | int) and f'{self.name}:{input_name} variation:{layer}' in self.ts_data.columns: # Case 1: {input_name} value and {input_name} variation
                    average_value = self.ts_data.loc[:, f'{self.name}:{input_name} variation:{layer}'].mean()
                    maximum_value = self.ts_data.loc[:, f'{self.name}:{input_name} variation:{layer}'].max()
                    variable_reference_value[layer] = self.info[input_name][id]
                    variable_time_series[layer] = self.ts_data.loc[:, f'{self.name}:{input_name} variation:{layer}']
                    if round(average_value, 1) != 1.0 or round(maximum_value,1) != 1.0:
                        print(f'WARNING!! Time series and price values for market {self.name} are not consistent. The time series for price variation will be multiplied by the reference {input_name}, so it should be either a value with mean = 1 or with max = 1')
                elif isinstance(self.info[input_name][id], float | int) and f'{self.name}:{input_name}:{layer}' in self.ts_data.columns:  # Case 2: {input_name} value and "{input_name}" column
                    average_value = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}'].mean()
                    maximum_value = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}'].max()
                    if round(average_value, 1) == 1.0 or round(maximum_value,1) == 1.0:
                        variable_reference_value[layer] = self.info[input_name][id]
                        variable_time_series[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}']
                        print(f'WARNING! Unit {self.name} you provided both a fixed price and a time-dependent "{input_name}". The latter has average 1, so it will be considered as adimensional')
                    else:
                        variable_reference_value[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}'].mean()
                        variable_time_series[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}']/variable_reference_value[layer]
                        if self.info[input_name][id] != 0.0:
                            print(f'WARNING!! Unit {self.name} was provided both with a fixed and a time-dependent price "{input_name}". The fixed value will be ignored')
                elif self.info[input_name][id] == 'file':
                    variable_reference_value[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}'].mean()
                    variable_time_series[layer] = self.ts_data.loc[:, f'{self.name}:{input_name}:{layer}']/variable_reference_value[layer]
                else:
                    raise ValueError(f'The "{input_name}" should be a list of float or include the "file" value. {self.info[input_name]} was provided for unit {self.name}')



class Process(Unit):
    """
    The process is a subclass of Unit. It models a unit for which the power is fixed
    """
    has_time_dependent_power: bool
    power: dict

    def __init__(self, name, info, problem):
        super().__init__(name, info, problem)  
        self.power = {}
        self.has_time_dependent_power = False
        # Assigining values to attributes
        self.check_default_values('Process')
        # If the process has only one layer, the input can be a single float
        self.read_power_input()
        if self.info['Type'] == 'Process (producer)':
            for layer, power in self.power.items():
                self.power[layer] = -power
                
    def read_power_input(self):
        if len(self.layers) == 1:  # One single value is acceptable only if the process only has one layer
            power_info = safe_to_list(self.info['Power'])
            if len(power_info) == 1:
                if isinstance(power_info[0], float|int):
                    self.power[self.layers[0]] = self.info['Power']
                elif power_info[0] == 'file':
                    self.power[self.layers[0]] = self.ts_data.loc[:, f'{self.name}:Power:{self.layers[0]}']
                    self.has_time_dependent_power = True
                else:
                    raise ValueError(f'The unit {self.name} only has one layer, so the input must be either a single value or the "file" string')    
            else:
                raise ValueError(f'The unit {self.name} only has one layer, so the input must be either a single value or the "file" string')
        elif isinstance(self.info['Power'], list):
            if len(self.info['Power']) == len(self.layers):
                for id, layer in enumerate(self.layers):
                    if isinstance(self.info['Power'][id], float|int):
                        self.power[layer] = self.info['Power'][id]
                    elif self.info['Power'][id] == 'file':
                        self.power[layer] = self.ts_data.loc[:, f'{self.name}:Power:{layer}']
                        self.has_time_dependent_power = True
                    else:
                        raise ValueError(f'The power input for unit {self.name} should be a list of either single values or the string "file"')
            else:
                raise ValueError(f'The unit {self.name} has a problem with the input data. The list that defines the layers has {len(self.layers)} values, while the list with the power values has {len(self.info["Power"])} values. They should be equal in length')
        else:
            raise ValueError(f'The unit {self.name} has more than one layer, so the power input must be a list')
                

class Utility(Unit):
    """
    Differently from Processes, utilities are not necessarily installed. They can be,
    or not be, installed
    """
    specific_capex: float | int | list
    lifetime: int | list
    specific_annualized_capex: float
    specific_opex_fix: float
    specific_opex_var: float
    max_installed_power: dict
    time_dependent_capacity_factor: pd.Series | None
    has_time_dependent_power: bool
    has_minimum_installed_power: bool
    has_minimum_size_if_installed: bool
    can_only_be_operated_on_off: bool
    
    def __init__(self, name, info, problem):
        super().__init__(name, info, problem)
        self.has_time_dependent_power = False
        self.check_default_values('Utility')
        self.specific_capex = self.info['Specific CAPEX']
        self.specific_opex_fix = self.info['Specific fix OPEX']
        self.specific_opex_var = self.info['Specific variable OPEX']
        self.lifetime = self.info['Lifetime']
        self.minimum_installed_power = self.info['Min installed power']
        self.minimum_size_if_installed = self.info['Min size if installed']
        self.has_minimum_installed_power = True if self.minimum_installed_power > 0 else False
        self.has_minimum_size_if_installed = True if self.minimum_size_if_installed > 0 else False
        self.can_only_be_operated_on_off = self.info['OnOff utility']
        self.max_installed_power = {l: 0 for l in self.layers}
        self.time_dependent_capacity_factor = {l: None for l in self.layers}
        self.eligible_for_tax_deduction = self.info['Eligible for tax deduction']
        self.calculate_annualized_capex(self.problem.interest_rate)
        self.read_max_installed_power()
        self.read_time_dependent_capacity_factor()

    def calculate_annualized_capex(self, interest_rate):
        # Calculates the annualized capital cost (specific) for each unit
        if isinstance(self.specific_capex, list):
            # If the data about the specific capex is a list, the calculation is done differently
            self.specific_annualized_capex = sum([self.specific_capex[i] / Utility.calculate_annualization_factor(self.lifetime[i], interest_rate) for i in range(len(self.lifetime))])
            self.specific_capex = sum([self.specific_capex[i] for i in range(len(self.lifetime))])
        else:
            self.specific_annualized_capex = self.specific_capex / Utility.calculate_annualization_factor(self.lifetime, interest_rate)
    
    def read_max_installed_power(self):
        if self.info['Type'] not in {'StorageUnit', 'ChargingUnit', 'DischargingUnit'}:
            if isinstance(self.info['Max installed power'], numbers.Number):
                if len(self.layers) == 1:
                    self.max_installed_power[self.layers[0]] = self.info['Max installed power']
                else:
                    raise ValueError(f'The maximum installed power for unit {self.name} should be a list of {len(self.layers)} elements. A single value was provided')
            else:
                for id, layer in enumerate(self.layers):
                    self.max_installed_power[layer] = self.info['Max installed power'][id]

    def read_time_dependent_capacity_factor(self):
        if self.ts_data is not None:
            real_column_names = [column for column in self.ts_data.columns if column not in {'typicalPeriods', 'timeSteps', 'timeStepsOfPeriod'}]
            if "Capacity factor" in [column.split(':')[1] for column in real_column_names]:
                self.time_dependent_capacity_factor = {}
                self.has_time_dependent_power = True
                if 'All layers' in [column.split(':')[2] for column in real_column_names] and len([column.split(':')[1] for column in real_column_names if column.split(':')[1] == 'Capacity factor']) == 1:
                    for layer in self.layers:
                        self.time_dependent_capacity_factor[layer] = self.ts_data.loc[:, f'{self.name}:Capacity factor:All layers']
                elif 'All layers' not in [column.split(':')[2] for column in real_column_names]:
                    for layer in self.layers:
                        if layer in [column.split(':')[2] for column in real_column_names]:
                            self.time_dependent_capacity_factor[layer] = self.ts_data.loc[:, f'{self.name}:Capacity factor:{layer}']
                        else:
                            self.time_dependent_capacity_factor[layer] = None
                else:
                    raise(BaseException, f'Something is wrong with the data provided for the time-dependent capacity factor of unit {self.name}. There should be either one column per unit layer, or one single column with key "All layers" for the layer')

    @staticmethod
    def calculate_annualization_factor(lifetime, interest_rate):
        # Calculates the annualization factor
        return ((interest_rate + 1)**lifetime - 1) / (interest_rate * (1 + interest_rate)**lifetime)

class StandardUtility(Utility):
    # This class does not add anything to a Utility, it is only used for classification purposes
    
    def __init__(self, name, info, interest_rate):
        super().__init__(name, info, interest_rate)
        # We never really define standard utilities as such. 
        info['Type'] = 'StandardUtility' if info['Type'] == 'Utility' else info['Type']


class StorageUnit(Utility):
    max_energy: float | int
    c_rate: float
    e_rate: float
    stored_energy_layer: str
    exchange_energy_layer: str
    daily_storage_loss_perc: float
    
    def __init__(self, name, info, problem):
        super().__init__(name, info, problem)
        self.check_default_values('StorageUnit')     
        # Reading class-speficif values
        self.exchange_energy_layer = self.layers[0]
        self.stored_energy_layer = StorageUnit.storage_layer_name(info)
        self.layers = [self.stored_energy_layer]
        self.max_energy = self.info['Max energy']
        self.c_rate = self.info['C-rate']
        self.e_rate = self.info['E-rate']
        self.daily_storage_loss_perc = self.info['Daily storage loss']

    @staticmethod
    def resolve_auxiliary_units(units: dict) -> dict:
        """Resolve top-level references before expanding the nested definitions."""
        resolved = units.copy()
        standalone = set()
        for name, info in units.items():
            if info['Type'] not in ('ChargingUnit', 'DischargingUnit'):
                continue
            storage_name = info.get('Storage unit')
            storage = units.get(storage_name)
            if not storage or storage['Type'] != 'StorageUnit':
                raise ValueError(f'{name}: expected Storage unit to reference a StorageUnit, got {storage_name!r}')
            direction = info['Type'].removesuffix('Unit')
            standalone.add((storage_name, direction))
            resolved[name] = StorageUnit.create_auxiliary_unit_info(
                storage_name, storage, direction, info | {'Name': name})

        for name, storage in units.items():
            if storage['Type'] != 'StorageUnit':
                continue
            for direction in ('Charging', 'Discharging'):
                if storage.get(f'{direction} unit info') is None:
                    if (name, direction) not in standalone:
                        raise ValueError(f'{name}: missing {direction} unit info or a separate {direction}Unit')
                    continue
                auxiliary = StorageUnit.create_auxiliary_unit_info(name, storage, direction)
                if auxiliary['Name'] in resolved:
                    raise ValueError(f"Duplicate unit name: {auxiliary['Name']}")
                resolved[auxiliary['Name']] = auxiliary
        return resolved

    @staticmethod
    def create_auxiliary_unit_info(storage_unit_name, storage_unit_info, aux_type: str, aux_unit_info=None) -> dict:
        """Apply storage defaults to a nested definition or an independent unit."""
        if aux_unit_info is None:
            nested = storage_unit_info[f'{aux_type} unit info']
            # Keep the original nested format's fields and storage-derived power limits.
            fields = ('Name', 'Main layer', 'Energy requirement layer', 'Specific CAPEX', 'Lifetime', 'Efficiency')
            aux_unit_info = {key: nested[key] for key in fields if key in nested}
        stored_energy_layer = StorageUnit.storage_layer_name(storage_unit_info)
        output = aux_unit_info.copy()
        output.setdefault('Name', f'{storage_unit_name}{aux_type.replace("ing","er")}')
        # Power coefficients are indexed by layer position. Fill in omitted layers in that order.
        layers = safe_to_list(output.get('Layers', storage_unit_info['Layers']))
        if not layers:
            raise ValueError(f"Missing exchange layer for {output['Name']}")
        expected = [layers[0], stored_energy_layer]
        requirement = output.get('Energy requirement layer')
        if requirement:
            expected.append(requirement)
        if layers != expected[:len(layers)] or len(set(expected)) != len(expected):
            raise ValueError(f"Invalid layers for {output['Name']}: expected distinct layers in order {expected}")
        output['Layers'] = expected
        output.setdefault('Main layer', stored_energy_layer)
        output['Type'] = f'{aux_type}Unit'
        output.setdefault('Specific CAPEX', None)
        output.setdefault('Lifetime', None)
        output.setdefault('Efficiency', None)
        power_key = f'Max {aux_type.lower()} power'
        if output.get(power_key) is None:
            rate = 'C-rate' if aux_type == 'Charging' else 'E-rate'
            storage = UNITS_DEFAULT_DATA['StorageUnit'] | {k: v for k, v in storage_unit_info.items() if v is not None}
            output[power_key] = storage['Max energy'] * storage[rate]
        output['Storage unit'] = storage_unit_name
        return output

    @staticmethod
    def storage_layer_name(storage_unit_info):
        return storage_unit_info.get('Stored energy layer') or f'Stored{safe_to_list(storage_unit_info["Layers"])[0]}'

class ChargingUnit(Utility):
    efficiency: float 
    max_charging_power: float
    
    def __init__(self, name, info, problem):
        super().__init__(name, info, problem)
        # Defining class-specific attributes
        self.storage_unit = info['Storage unit']
        # Checking default values
        self.check_default_values('ChargingUnit')
        # Assigning values
        self.max_charging_power = self.info['Max charging power']
        self.efficiency = self.info['Efficiency']
        if info['Energy requirement layer']:
            if info['Energy requirement layer'] not in self.layers:
                self.layers.append(info['Energy requirement layer'])
            self.max_installed_power = {
                self.layers[0]: -self.max_charging_power,
                self.layers[1]: self.max_charging_power,
                self.layers[2]: -self.max_charging_power * (1-self.efficiency)}
        else:
            self.max_installed_power = {
                self.layers[0]: -self.max_charging_power,
                self.layers[1]: self.max_charging_power * self.efficiency}

class DischargingUnit(Utility):
    efficiency: float
    max_discharging_power: float
    
    def __init__(self, name, info, interest_rate):
        super().__init__(name, info, interest_rate)
        # Defining class-specific attributes
        self.storage_unit = info['Storage unit']
        # Checking default values
        self.check_default_values('DischargingUnit')
        # Assigning values
        self.max_discharging_power = self.info['Max discharging power']
        self.efficiency = self.info['Efficiency']
        if info['Energy requirement layer']:
            if info['Energy requirement layer'] not in self.layers:
                self.layers.append(info['Energy requirement layer'])
            self.max_installed_power = {
                self.layers[0]: self.max_discharging_power,
                self.layers[1]: -self.max_discharging_power,
                self.layers[2]: -self.max_discharging_power * (1-self.efficiency)}
        else:
            self.max_installed_power = {
                self.layers[0]: self.max_discharging_power * self.efficiency,
                self.layers[1]: -self.max_discharging_power}



class Market(Utility):
    energy_price: dict
    energy_price_variation: dict | None
    has_time_dependent_energy_prices: dict
    
    def __init__(self, name, info, problem):
        super().__init__(name, info, problem)
        match info['Type']:
            case 'PurchaseMarket' | 'Market':
                pass
            case 'SellingMarket':
                for layer_name, max_power in self.max_installed_power.items():
                    self.max_installed_power[layer_name] = -max_power
        self.check_default_values('Market')
        self.read_variable_input(input_name='Price', attribute_name='energy_price')
        self.read_variable_input(input_name='Emission factor', attribute_name='emission_factor')

    def check_data_consistency(self):
        assert len(self.layers) == len(self.activation_frequency)
        assert len(self.layers) == len(self.energy_price)
        # Da finire
