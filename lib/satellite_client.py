"""
Високо-ниво клиент за комуникация със сателитните подсистеми.

Обгръща автоматично генерираните FP_API класове (от FIDL дефинициите)
и предоставя прости Python методи за всяка команда.

Поток на данните за всяка команда:
    1. Извикваш client.obc_get_uptime()
    2. Клиентът сериализира заявката: obc_api.req_get_uptime() → bytearray
       (FP Header + payload, little-endian)
    3. Транспортният слой изпраща байтовете и получава отговор
    4. Клиентът десериализира отговора: obc_api.resp_parse(bytes) → dict
    5. Връща dict с парсираните полета

Зареждане на API класовете:
    Автогенерираните модули са в директории с точки в имената (v4.1, v3.0),
    което не е валидно за Python import. Затова използваме importlib за
    динамично зареждане на модулите.

Поддържани подсистеми:
    - OBC (protocol_id=14):      uptime, GPO, I2C, reset counters, MAC
    - ConOps (protocol_id=16):   mode transitions, thresholds, AOCS control
    - Telemetry (protocol_id=258): start/stop, presets, stats, file sink
    - Beacons (protocol_id=257):  enable/disable, presets, TX config
"""

import sys
import os
import logging
import time
import importlib.util

from .transport import TransportBase

logger = logging.getLogger(__name__)

# Път до автогенерираните Python API-та от FIDL дефинициите.
# Структура: src-gen-py/{interface}/{version}/gen/{Interface}ClientApp.py
SRC_GEN_DIR = os.path.abspath(os.path.join(
    os.path.dirname(__file__), '..', '..', 'workshops', 'w3_desksat', 'src-gen-py'
))


def _load_module(name: str, module_dir: str, filename: str):
    """Зарежда Python модул от директория с нестандартно именуване.

    Проблем: Директориите използват точки (v4.1), които Python не позволява
    в import пътища. Решение: importlib за ръчно зареждане.

    Всеки клиентски модул зависи от SerDesHelpers.py (сериализация/десериализация),
    който е в същата директория. Затова първо зареждаме SerDesHelpers,
    след което зареждаме самия клиентски модул с правилен __package__,
    за да работят relative imports (from .SerDesHelpers import SerDesHelpers).
    """
    # Стъпка 1: Зареждаме SerDesHelpers (зависимост на клиентския модул)
    helpers_path = os.path.join(module_dir, 'SerDesHelpers.py')
    helpers_spec = importlib.util.spec_from_file_location(f"{name}.SerDesHelpers", helpers_path)
    helpers_mod = importlib.util.module_from_spec(helpers_spec)
    sys.modules[f"{name}.SerDesHelpers"] = helpers_mod
    sys.modules[helpers_spec.name] = helpers_mod
    helpers_spec.loader.exec_module(helpers_mod)

    # Стъпка 2: Зареждаме клиентския модул (напр. obcClientApp.py)
    client_path = os.path.join(module_dir, filename)
    pkg_name = name
    client_spec = importlib.util.spec_from_file_location(
        f"{pkg_name}.{filename[:-3]}", client_path,
        submodule_search_locations=[module_dir]
    )
    client_mod = importlib.util.module_from_spec(client_spec)
    # Задаваме __package__ за да работи "from .SerDesHelpers import ..."
    client_mod.__package__ = pkg_name
    sys.modules[client_spec.name] = client_mod
    client_spec.loader.exec_module(client_mod)
    return client_mod


def _load_api_classes():
    """Зарежда всички FP_API класове от автогенерирания код.

    Маппинг:
        'obc'       → obc/v4.1/gen/obcClientApp.py       → FP_API_OBC
        'conops'    → conops/v3.0/gen/conopsClientApp.py  → FP_API_CONOPS
        'telemetry' → telemetry/v2.2/gen/telemetryClientApp.py → FP_API_TELEMETRY
        'beacons'   → Beacons/v1.0/gen/BeaconsClientApp.py     → FP_API_BEACONS
    """
    modules = {
        'obc': ('obc/v4.1/gen', 'obcClientApp.py', 'FP_API_OBC'),
        'conops': ('conops/v3.0/gen', 'conopsClientApp.py', 'FP_API_CONOPS'),
        'telemetry': ('telemetry/v2.2/gen', 'telemetryClientApp.py', 'FP_API_TELEMETRY'),
        'beacons': ('Beacons/v1.0/gen', 'BeaconsClientApp.py', 'FP_API_BEACONS'),
    }
    classes = {}
    for key, (rel_path, filename, class_name) in modules.items():
        module_dir = os.path.join(SRC_GEN_DIR, rel_path)
        mod = _load_module(f"_sat_gen_{key}", module_dir, filename)
        classes[key] = getattr(mod, class_name)
    return classes


# Singleton кеш за заредените API класове (зареждат се само веднъж)
_API_CLASSES = None


def _get_api_classes():
    """Lazy-load на API класовете (singleton pattern)."""
    global _API_CLASSES
    if _API_CLASSES is None:
        _API_CLASSES = _load_api_classes()
    return _API_CLASSES


class SatelliteClient:
    """Унифициран клиент за комуникация с всички подсистеми на сателита.

    Принцип на работа:
        За всяка FIDL команда (напр. get_uptime) има два метода в API класа:
        - req_get_uptime() → bytearray (сериализирана заявка)
        - resp_get_uptime(data) → dict (десериализиран отговор)

        SatelliteClient опростява това до един метод:
        - obc_get_uptime() → dict
        който вътрешно извиква req_ → transport → resp_parse
    """

    def __init__(self, transport: TransportBase):
        self.transport = transport
        # Инстанцираме API класовете за всяка подсистема
        apis = _get_api_classes()
        self.obc_api = apis['obc']()            # OBC general interface v4.1
        self.conops_api = apis['conops']()      # ConOps state machine v3.0
        self.telemetry_api = apis['telemetry']() # Telemetry service v2.2
        self.beacons_api = apis['beacons']()    # Beacon service v1.0

    def connect(self):
        """Установява връзка с OBC през транспортния слой."""
        self.transport.connect()

    def disconnect(self):
        """Прекъсва връзката с OBC."""
        self.transport.disconnect()

    def _send_and_parse(self, api, request_bytes: bytearray) -> dict:
        """Централен метод: изпраща заявка и парсва отговора.

        1. Изпраща request_bytes през транспорта
        2. Получава response bytes
        3. Парсва ги чрез api.resp_parse() — автоматично определя
           func_id от FP Header-а и извиква правилния response parser
        4. Връща dict с парсираните полета
        """
        response_bytes = self.transport.send_and_receive(request_bytes)
        return api.resp_parse(response_bytes)

    # ==================== OBC методи (protocol_id=14) ====================
    # Тези методи покриват FIDL интерфейса "obc" v4.1
    # Всеки метод следва шаблона: serialize → send → receive → deserialize

    def obc_get_uptime(self) -> dict:
        """Връща uptime на OBC в секунди от последния reset.
        Отговор: {'uint32__uptime': <int>}
        Изисквано от: Environmental Test Procedure Sec 1.3 (стъпка 1)
        """
        req = self.obc_api.req_get_uptime()
        return self._send_and_parse(self.obc_api, req)

    def obc_get_reset_counters(self) -> dict:
        """Чете всички reset counter-и (10 типа).
        Отговор: {'s__status': ResetCountersInfo} с полета uint32__por, uint32__wwd, ...
        Изисквано от: Environmental Test Procedure Sec 1.3 (стъпка 3 — boot count)
        """
        req = self.obc_api.req_get_reset_counters()
        return self._send_and_parse(self.obc_api, req)

    def obc_clear_reset_counter(self, counter_id: int) -> dict:
        """Нулира reset counter. counter_id=10 (ALL) нулира всички.
        Отговор: {'e__StandardResult__op_result': enum}
        """
        req = self.obc_api.req_clear_reset_counter(counter_id)
        return self._send_and_parse(self.obc_api, req)

    def obc_get_all_gpo_values(self) -> dict:
        """Чете състоянието на всички 7 GPO порта (NVM + active).
        Отговор: {'s__gpo': GpoPortsGetStruct, 'e__StandardResult__result': enum}
        Изисквано от: Environmental Test Procedure Sec 1.3 (стъпка 2 — GPO pins)
        """
        req = self.obc_api.req_get_all_gpo_values()
        return self._send_and_parse(self.obc_api, req)

    def obc_set_all_gpo_values(self, gpo_struct) -> dict:
        """Задава стойности на GPO портовете (SET/RESET/DONT_TOUCH)."""
        req = self.obc_api.req_set_all_gpo_values(gpo_struct)
        return self._send_and_parse(self.obc_api, req)

    def obc_get_i2c_pull_ups_state(self) -> dict:
        """Чете състоянието на I2C pull-up резисторите (system + payload bus)."""
        req = self.obc_api.req_get_i2c_pull_ups_state()
        return self._send_and_parse(self.obc_api, req)

    def obc_set_i2c_pull_ups_state(self, pull_up_state) -> dict:
        """Конфигурира I2C pull-up резисторите."""
        req = self.obc_api.req_set_i2c_pull_ups_state(pull_up_state)
        return self._send_and_parse(self.obc_api, req)

    def obc_trigger_reset(self, mode: int) -> dict:
        """Предизвиква reset на OBC с указания ApplicationMode (0=APP, 1=BOOTLOADER)."""
        req = self.obc_api.req_trigger_reset_in_mode(mode)
        return self._send_and_parse(self.obc_api, req)

    def obc_get_device_mac_address(self, device_id: int) -> dict:
        """Чете MAC адреса на устройство от NVM address book."""
        req = self.obc_api.req_get_device_mac_address(device_id)
        return self._send_and_parse(self.obc_api, req)

    def obc_set_device_mac_address(self, new_mac: int, device_id: int) -> dict:
        """Записва нов MAC адрес в NVM address book."""
        req = self.obc_api.req_set_device_mac_address(new_mac, device_id)
        return self._send_and_parse(self.obc_api, req)

    # ==================== ConOps методи (protocol_id=16) ====================
    # ConOps (Concept of Operations) управлява state machine-а на сателита:
    # SAFE → IDLE → MISSION, с автоматични преходи базирани на thresholds

    def conops_get_op_mode(self) -> dict:
        """Текущ операционен режим: SAFE(1), IDLE(5), MISSION(6)."""
        req = self.conops_api.req_get_op_mode()
        return self._send_and_parse(self.conops_api, req)

    def conops_send_event(self, event_type: int) -> dict:
        """Изпраща събитие към ConOps state machine-а.
        Events: RESET(0), ENTER_IDLE_FROM_SAFE(2), ENTER_SAFE(4), и др.
        """
        req = self.conops_api.req_send_new_event(event_type)
        return self._send_and_parse(self.conops_api, req)

    def conops_get_thresh_val(self, thresh_type: int) -> dict:
        """Чете конкретна threshold стойност (VBATT, TBATT, angular velocity)."""
        req = self.conops_api.req_get_thresh_val(thresh_type)
        return self._send_and_parse(self.conops_api, req)

    def conops_set_thresh_val(self, thresh_value: int, thresh_type: int) -> dict:
        """Задава конкретна threshold стойност."""
        req = self.conops_api.req_set_thresh_val(thresh_value, thresh_type)
        return self._send_and_parse(self.conops_api, req)

    def conops_get_all_thresh_val(self) -> dict:
        """Чете всички 7 threshold стойности наведнъж."""
        req = self.conops_api.req_get_all_thresh_val()
        return self._send_and_parse(self.conops_api, req)

    def conops_set_all_thresh_val(self, thresh_vals) -> dict:
        """Задава всички threshold стойности наведнъж."""
        req = self.conops_api.req_set_all_thresh_val(thresh_vals)
        return self._send_and_parse(self.conops_api, req)

    def conops_request_mission_mode_enter(self, timeout_ms: int) -> dict:
        """Влизане в MISSION mode с timeout (автоматичен преход към IDLE след timeout)."""
        req = self.conops_api.req_request_mission_mode_enter(timeout_ms)
        return self._send_and_parse(self.conops_api, req)

    def conops_request_mission_mode_exit(self) -> dict:
        """Ръчно излизане от MISSION mode (преход към IDLE)."""
        req = self.conops_api.req_request_mission_mode_exit()
        return self._send_and_parse(self.conops_api, req)

    def conops_get_default_control_mode(self, conops_mode: int) -> dict:
        """Чете AOCS control mode по подразбиране за даден ConOps режим."""
        req = self.conops_api.req_get_default_control_mode(conops_mode)
        return self._send_and_parse(self.conops_api, req)

    def conops_set_default_control_mode(self, conops_mode: int, control_mode) -> dict:
        """Задава AOCS control mode по подразбиране."""
        req = self.conops_api.req_set_default_control_mode(conops_mode, control_mode)
        return self._send_and_parse(self.conops_api, req)

    def conops_set_force_allow_payloads(self, is_allowed: int) -> dict:
        """Разрешава/забранява payload-и във всички ConOps режими (SafeBool: 0/255)."""
        req = self.conops_api.req_set_force_allow_payloads(is_allowed)
        return self._send_and_parse(self.conops_api, req)

    def conops_get_force_allow_payloads(self) -> dict:
        """Чете флага за разрешение на payload-и."""
        req = self.conops_api.req_get_force_allow_payloads()
        return self._send_and_parse(self.conops_api, req)

    # ==================== Telemetry методи (protocol_id=258) ====================
    # Телеметрия: събира данни от DataCache, записва на SD карта, управлява presets

    def tlm_start(self, instance_id: int, hold_time_sec: int) -> dict:
        """Стартира телеметрично събиране. hold_time=0 → ръчно спиране."""
        req = self.telemetry_api.req_startTelemetry(instance_id, hold_time_sec)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_stop(self, instance_id: int, hold_time_sec: int) -> dict:
        """Спира телеметричното събиране. hold_time=0 → ръчно стартиране."""
        req = self.telemetry_api.req_stopTelemetry(instance_id, hold_time_sec)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_get_general_config(self, instance_id: int) -> dict:
        """Чете общата конфигурация на телеметрията (auto_start_en)."""
        req = self.telemetry_api.req_getTelemetryGeneralConfig(instance_id)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_set_general_config(self, instance_id: int, cfg) -> dict:
        """Задава общата конфигурация на телеметрията."""
        req = self.telemetry_api.req_setTelemetryGeneralConfig(instance_id, cfg)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_get_operation_stats(self, instance_id: int) -> dict:
        """Чете оперативна статистика: is_started, msg_pushed_cnt, discarded, и др."""
        req = self.telemetry_api.req_getTelemetryOperationStats(instance_id)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_get_active_preset(self, instance_id: int) -> dict:
        """Текущ активен preset за телеметрията."""
        req = self.telemetry_api.req_getActivePreset(instance_id)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_set_active_preset(self, instance_id: int, preset_id: int) -> dict:
        """Сменя активния preset (до следващ reboot или restoreActivePreset)."""
        req = self.telemetry_api.req_setActivePreset(instance_id, preset_id)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_get_file_sink_config(self, instance_id: int) -> dict:
        """Чете конфигурацията за запис на телеметрия на SD карта."""
        req = self.telemetry_api.req_getTelemetryFileSinkConfig(instance_id)
        return self._send_and_parse(self.telemetry_api, req)

    def tlm_clean_files(self, instance_id: int) -> dict:
        """Изтрива всички телеметрични файлове от SD картата (НЕОБРАТИМО)."""
        req = self.telemetry_api.req_cleanTelemetryFiles(instance_id)
        return self._send_and_parse(self.telemetry_api, req)

    # ==================== Beacons методи (protocol_id=257) ====================
    # Beacons: периодични радио-предавания с телеметрични данни

    def bcn_get_general_config(self) -> dict:
        """Чете beacon конфигурация: enable, TX period, inter-frame period."""
        req = self.beacons_api.req_getBeaconGeneralConfig()
        return self._send_and_parse(self.beacons_api, req)

    def bcn_set_general_config(self, cfg) -> dict:
        """Задава beacon конфигурация."""
        req = self.beacons_api.req_setBeaconGeneralConfig(cfg)
        return self._send_and_parse(self.beacons_api, req)

    def bcn_get_active_preset(self) -> dict:
        """Текущ активен beacon preset."""
        req = self.beacons_api.req_getActivePreset()
        return self._send_and_parse(self.beacons_api, req)

    def bcn_set_active_preset(self, preset_id: int) -> dict:
        """Сменя активния beacon preset."""
        req = self.beacons_api.req_setActivePreset(preset_id)
        return self._send_and_parse(self.beacons_api, req)

    def bcn_restore_active_preset(self) -> dict:
        """Връща beacon preset-а към автономен режим (управляван от ConOps)."""
        req = self.beacons_api.req_restoreActivePreset()
        return self._send_and_parse(self.beacons_api, req)

    # ==================== Utility методи ====================

    def wait_for_boot(self, wait_sec: int = 10):
        """Изчакване след включване/reset на OBC (boot sequence)."""
        logger.info(f"Waiting {wait_sec}s for OBC boot...")
        time.sleep(wait_sec)

    def get_result_value(self, response: dict, key: str = None) -> int:
        """Извлича StandardResult стойността от отговор.

        Различните подсистеми използват различни имена за result полето:
        - OBC:       'e__StandardResult__result' или 'e__StandardResult__op_result'
        - Telemetry: 'e__StandardResult__res'
        - ConOps:    'e__StandardResult__op_result'

        Този метод търси автоматично правилния ключ.
        """
        if key and key in response:
            return response[key].value

        # Опитваме известните ключове в ред на приоритет
        result_keys = [
            'e__StandardResult__result',
            'e__StandardResult__op_result',
            'e__StandardResult__res',
        ]
        for k in result_keys:
            if k in response:
                return response[k].value

        # Последен опит: търсим всеки ключ съдържащ 'StandardResult'
        for k, v in response.items():
            if 'StandardResult' in k or 'result' in k.lower():
                if hasattr(v, 'value'):
                    return v.value

        raise KeyError(f"No StandardResult found in response: {list(response.keys())}")

    def is_success(self, response: dict) -> bool:
        """Проверява дали отговорът е SUCCESS (стойност 0)."""
        return self.get_result_value(response) == 0
