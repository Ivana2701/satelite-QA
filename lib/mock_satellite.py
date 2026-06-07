"""
Stateful mock satellite simulator.
Builds byte-accurate FP Header + payload responses for all subsystems.
Tracks internal state: ConOps mode, telemetry, thresholds, GPO, beacons.
"""

import time
import struct
import logging

logger = logging.getLogger(__name__)

# FP Header: u16ProtoId + u32FuncId + u16seqId + u8ErrCode = 9 bytes (LE)
# Response funcId has bit 31 set (stripped by deserializer)
RESPONSE_BIT = 0x80000000

# Protocol IDs
PROTO_OBC = 14
PROTO_CONOPS = 16
PROTO_TELEMETRY = 258   # 0x102
PROTO_BEACONS = 257     # 0x101

# StandardResult
SUCCESS = 0
ERROR = 1
INVALID_ARGS = 2

# ConOps modes
MODE_SAFE = 1
MODE_SAFE_ENTRY = 2
MODE_IDLE = 5
MODE_MISSION = 6

# ConOps events
EVT_RESET = 0
EVT_PERIODIC = 1
EVT_ENTER_IDLE_FROM_SAFE = 2
EVT_ENTER_IDLE_FROM_MISSION = 3
EVT_ENTER_SAFE = 4
EVT_ENTER_MISSION = 5


def _le(fmt, val):
    """Serialize a value as little-endian bytes."""
    return struct.pack('<' + fmt, val)


def _fp_header(proto_id: int, func_id: int) -> bytearray:
    """Build an FP response header."""
    hdr = bytearray()
    hdr += _le('H', proto_id)                       # u16ProtoId
    hdr += _le('I', func_id | RESPONSE_BIT)         # u32FuncId with response bit
    hdr += _le('H', 0)                               # u16seqId
    hdr += _le('B', 0)                               # u8ErrCode
    return hdr


def _result(val: int = SUCCESS) -> bytearray:
    """StandardResult enum (uint8)."""
    return _le('B', val)


class MockSatelliteState:
    """Holds the full simulated state of the satellite."""

    def __init__(self):
        self.boot_time = time.time() - 30  # simulate 30s since boot

        # OBC state
        self.gpo_ports = [
            (0, 0),   # gpo_1: (nvm, active)
            (0, 0),   # gpo_2
            (0, 0),   # gpo_3
            (0, 0),   # gpo_5
            (0, 0),   # gpo_4_6
            (0, 0),   # gpo_7
            (0, 0),   # gpo_8
        ]
        self.i2c_pull_ups = (1, 0, 1, 0)  # sys_4K7, sys_10K, pld_4K7, pld_10K
        self.reset_counters = {
            'wwd': 0, 'iwd': 0, 'lpr': 0, 'por': 1, 'rst_pin': 0,
            'bor': 0, 'hard_fault': 0, 'mem_fault': 0, 'bus_fault': 0, 'usage_fault': 0,
        }
        self.mac_addresses = {0: 1, 1: 2, 2: 3}

        # ConOps state
        self.conops_mode = MODE_SAFE
        self.thresholds = {
            'v_batt_safe': 6500,
            't_batt_safe_lower': -10,
            't_batt_safe_upper': 60,
            'ang_vel_max': 1200,
            'ang_vel_low': 200,
            'ang_vel_y_thom_high': 800,
            'ang_vel_y_thom_low': 100,
        }
        self.force_allow_payloads = 0  # SafeBool FALSE
        self.default_control_modes = {
            0: (0, 0.0, 0.0, 0.0),  # SAFE: (AocsState, param1, param2, param3)
            1: (4, 0.0, 0.0, 0.0),  # IDLE: Y_THOMSON
        }
        self.mission_timeout_start = None
        self.mission_timeout_ms = 0

        # Telemetry state
        self.tlm_auto_start = 1
        self.tlm_started = False
        self.tlm_msg_pushed = 0
        self.tlm_msg_popped = 0
        self.tlm_discarded = 0
        self.tlm_active_preset = 0
        self.tlm_file_size_limit_kb = 1024
        self.tlm_max_log_files = 10
        self.tlm_start_time = None
        self.tlm_hold_time_sec = 0

        # Beacons state
        self.bcn_enabled = 0xFF       # safe_bool TRUE
        self.bcn_chunk_transfer = 0x00
        self.bcn_tx_period = 20000     # ms
        self.bcn_inter_frame = 500     # ms
        self.bcn_active_preset = 0

    def get_uptime(self) -> int:
        return int(time.time() - self.boot_time)

    def _check_mission_timeout(self):
        if (self.conops_mode == MODE_MISSION and
                self.mission_timeout_start is not None and
                self.mission_timeout_ms > 0):
            elapsed = (time.time() - self.mission_timeout_start) * 1000
            if elapsed >= self.mission_timeout_ms:
                self.conops_mode = MODE_IDLE
                self.mission_timeout_start = None

    def _check_telemetry_hold_time(self):
        """Auto-stop telemetry if hold_time has elapsed."""
        if (self.tlm_started and self.tlm_hold_time_sec > 0 and
                self.tlm_start_time is not None):
            elapsed = time.time() - self.tlm_start_time
            if elapsed >= self.tlm_hold_time_sec:
                self.tlm_started = False
                self.tlm_hold_time_sec = 0

    def _simulate_telemetry_tick(self):
        self._check_telemetry_hold_time()
        if self.tlm_started:
            self.tlm_msg_pushed += 5  # simulate ~5 messages per call


class MockSatelliteResponder:
    """Processes requests and returns byte-accurate responses."""

    def __init__(self):
        self.state = MockSatelliteState()
        self._handlers = {
            PROTO_OBC: self._handle_obc,
            PROTO_CONOPS: self._handle_conops,
            PROTO_TELEMETRY: self._handle_telemetry,
            PROTO_BEACONS: self._handle_beacons,
        }

    def process_request(self, request: bytearray) -> bytearray:
        """Parse a request and return the appropriate response."""
        if len(request) < 9:
            return bytearray()

        proto_id = int.from_bytes(request[0:2], 'little')
        func_id = int.from_bytes(request[2:6], 'little')
        payload = request[9:]  # everything after FP header

        handler = self._handlers.get(proto_id)
        if handler:
            return handler(proto_id, func_id, payload)

        logger.warning(f"Mock: unknown protocol {proto_id}")
        return bytearray()

    # ==================== OBC ====================

    def _handle_obc(self, proto_id, func_id, payload) -> bytearray:
        hdr = _fp_header(proto_id, func_id)
        s = self.state

        if func_id == 0x0E:  # get_all_gpo_values
            body = bytearray()
            for nvm, active in s.gpo_ports:
                body += _le('B', nvm) + _le('B', active)
            body += _result(SUCCESS)
            return hdr + body

        elif func_id == 0x0F:  # set_all_gpo_values
            # Parse 7 ports * 2 bytes (set_nvm, set_active) each
            if len(payload) >= 14:
                for i in range(7):
                    set_nvm = payload[i * 2]
                    set_active = payload[i * 2 + 1]
                    nvm, active = s.gpo_ports[i]
                    if set_nvm == 1:    # SET
                        nvm = 1
                    elif set_nvm == 2:  # RESET
                        nvm = 0
                    if set_active == 1:
                        active = 1
                    elif set_active == 2:
                        active = 0
                    s.gpo_ports[i] = (nvm, active)
            return hdr + _result(SUCCESS)

        elif func_id == 0x12:  # get_i2c_pull_ups_state
            # NVM state + IO state (same values)
            pull = bytearray()
            for val in s.i2c_pull_ups:
                pull += _le('B', val)
            return hdr + pull + pull  # nvm + io identical

        elif func_id == 0x13:  # set_i2c_pull_ups_state
            if len(payload) >= 4:
                s.i2c_pull_ups = (payload[0], payload[1], payload[2], payload[3])
            io_state = bytearray()
            for val in s.i2c_pull_ups:
                io_state += _le('B', val)
            return hdr + io_state

        elif func_id == 0x18:  # get_uptime
            return hdr + _le('I', s.get_uptime())

        elif func_id == 0x2A:  # get_reset_counters
            body = bytearray()
            for key in ['wwd', 'iwd', 'lpr', 'por', 'rst_pin',
                        'bor', 'hard_fault', 'mem_fault', 'bus_fault', 'usage_fault']:
                body += _le('I', s.reset_counters[key])
            return hdr + body

        elif func_id == 0x2B:  # clear_reset_counter
            counter_id = payload[0] if payload else 10
            if counter_id == 10:  # ALL
                for k in s.reset_counters:
                    s.reset_counters[k] = 0
            else:
                keys = list(s.reset_counters.keys())
                if counter_id < len(keys):
                    s.reset_counters[keys[counter_id]] = 0
            return hdr + _result(SUCCESS)

        elif func_id == 0x36:  # trigger_reset_in_mode
            return hdr + _result(SUCCESS)

        elif func_id == 0x40:  # set_device_mac_address
            if len(payload) >= 2:
                new_mac, device_id = payload[0], payload[1]
                s.mac_addresses[device_id] = new_mac
            return hdr + _result(SUCCESS)

        elif func_id == 0x41:  # get_device_mac_address
            device_id = payload[0] if payload else 0
            mac = s.mac_addresses.get(device_id, 0)
            return hdr + _le('B', mac) + _result(SUCCESS)

        return hdr + _result(ERROR)

    # ==================== ConOps ====================

    def _handle_conops(self, proto_id, func_id, payload) -> bytearray:
        hdr = _fp_header(proto_id, func_id)
        s = self.state
        s._check_mission_timeout()

        if func_id == 0x00:  # send_new_event
            event = payload[0] if payload else 0
            result = SUCCESS
            if event == EVT_RESET:
                s.conops_mode = MODE_SAFE
            elif event == EVT_ENTER_IDLE_FROM_SAFE:
                if s.conops_mode in (MODE_SAFE, MODE_SAFE_ENTRY):
                    s.conops_mode = MODE_IDLE
                else:
                    result = ERROR
            elif event == EVT_ENTER_IDLE_FROM_MISSION:
                if s.conops_mode == MODE_MISSION:
                    s.conops_mode = MODE_IDLE
                else:
                    result = ERROR
            elif event == EVT_ENTER_SAFE:
                s.conops_mode = MODE_SAFE
            elif event == EVT_ENTER_MISSION:
                if s.conops_mode == MODE_IDLE:
                    s.conops_mode = MODE_MISSION
                else:
                    result = ERROR
            return hdr + _result(result)

        elif func_id == 0x01:  # get_op_mode
            return hdr + _result(SUCCESS) + _le('B', s.conops_mode)

        elif func_id == 0x02:  # set_thresh_val
            if len(payload) >= 5:
                value = int.from_bytes(payload[0:4], 'little', signed=True)
                thresh_type = payload[4]
                keys = ['default', 'v_batt_safe', 't_batt_safe_lower', 't_batt_safe_upper',
                        'ang_vel_max', 'ang_vel_low', 'ang_vel_y_thom_high', 'ang_vel_y_thom_low']
                if 1 <= thresh_type < len(keys):
                    s.thresholds[keys[thresh_type]] = value
            return hdr + _result(SUCCESS)

        elif func_id == 0x03:  # get_thresh_val
            thresh_type = payload[0] if payload else 0
            keys = ['default', 'v_batt_safe', 't_batt_safe_lower', 't_batt_safe_upper',
                    'ang_vel_max', 'ang_vel_low', 'ang_vel_y_thom_high', 'ang_vel_y_thom_low']
            value = 0
            if 1 <= thresh_type < len(keys):
                value = s.thresholds[keys[thresh_type]]
            return hdr + _result(SUCCESS) + _le('i', value)

        elif func_id == 0x04:  # set_all_thresh_val
            if len(payload) >= 28:
                keys = ['v_batt_safe', 't_batt_safe_lower', 't_batt_safe_upper',
                        'ang_vel_max', 'ang_vel_low', 'ang_vel_y_thom_high', 'ang_vel_y_thom_low']
                for i, k in enumerate(keys):
                    s.thresholds[k] = int.from_bytes(payload[i*4:(i+1)*4], 'little', signed=True)
            return hdr + _result(SUCCESS)

        elif func_id == 0x05:  # get_all_thresh_val
            body = _result(SUCCESS)
            for k in ['v_batt_safe', 't_batt_safe_lower', 't_batt_safe_upper',
                       'ang_vel_max', 'ang_vel_low', 'ang_vel_y_thom_high', 'ang_vel_y_thom_low']:
                body += _le('i', s.thresholds[k])
            return hdr + body

        elif func_id == 0x06:  # request_mission_mode_enter
            if s.conops_mode == MODE_IDLE:
                s.conops_mode = MODE_MISSION
                if len(payload) >= 4:
                    s.mission_timeout_ms = int.from_bytes(payload[0:4], 'little')
                    s.mission_timeout_start = time.time()
                return hdr + _result(SUCCESS)
            return hdr + _result(ERROR)

        elif func_id == 0x07:  # request_mission_mode_exit
            if s.conops_mode == MODE_MISSION:
                s.conops_mode = MODE_IDLE
                s.mission_timeout_start = None
            return hdr + _result(SUCCESS)

        elif func_id == 0x08:  # get_default_control_mode
            mode_idx = payload[0] if payload else 0
            aocs, p1, p2, p3 = s.default_control_modes.get(mode_idx, (0, 0.0, 0.0, 0.0))
            body = _result(SUCCESS)
            body += _le('B', aocs)
            body += struct.pack('<f', p1) + struct.pack('<f', p2) + struct.pack('<f', p3)
            return hdr + body

        elif func_id == 0x09:  # set_default_control_mode
            body = _result(SUCCESS)
            # Echo back a control mode (aocs=0, params=0)
            body += _le('B', 0)
            body += struct.pack('<f', 0.0) * 3
            return hdr + body

        elif func_id == 0x0A:  # set_force_allow_payloads
            if payload:
                s.force_allow_payloads = payload[0]
            return hdr + _result(SUCCESS)

        elif func_id == 0x0B:  # get_force_allow_payloads
            return hdr + _le('B', s.force_allow_payloads)

        return hdr + _result(ERROR)

    # ==================== Telemetry ====================

    def _handle_telemetry(self, proto_id, func_id, payload) -> bytearray:
        hdr = _fp_header(proto_id, func_id)
        s = self.state
        s._simulate_telemetry_tick()

        if func_id == 0x00:  # getTelemetryGeneralConfig
            return hdr + _result(SUCCESS) + _le('B', s.tlm_auto_start)

        elif func_id == 0x01:  # setTelemetryGeneralConfig
            if len(payload) >= 2:
                s.tlm_auto_start = payload[1]  # byte 0 = instance, byte 1 = auto_start
            return hdr + _result(SUCCESS)

        elif func_id == 0x04:  # setActivePreset
            if len(payload) >= 2:
                s.tlm_active_preset = payload[1]
            return hdr + _result(SUCCESS) + _le('B', 3)  # avail_presets_cnt=3

        elif func_id == 0x05:  # getActivePreset
            return hdr + _result(SUCCESS) + _le('B', s.tlm_active_preset)

        elif func_id == 0x06:  # restoreActivePreset
            s.tlm_active_preset = 0
            return hdr + _result(SUCCESS)

        elif func_id == 0x07:  # getTelemetryFileSinkConfig
            body = _result(SUCCESS)
            body += _le('B', 0)  # SIZE_LIMIT type
            body += _le('I', s.tlm_file_size_limit_kb)
            body += _le('H', s.tlm_max_log_files)
            return hdr + body

        elif func_id == 0x0B:  # cleanTelemetryFiles
            return hdr + _result(SUCCESS)

        elif func_id == 0x0C:  # getTelemetryOperationStats
            body = _result(SUCCESS)
            body += _le('B', 1 if s.tlm_started else 0)  # is_started
            body += _le('I', s.tlm_msg_pushed)            # msg_pushed_cnt
            body += _le('I', s.tlm_msg_popped)            # msg_popped_cnt
            body += _le('I', 4096)                         # free_bytes_min
            body += _le('I', s.tlm_discarded)             # discarded_messages_cnt
            body += _le('I', 10)                           # max_number_of_batch_msg
            body += _le('I', 0)                            # active_slot_id
            return hdr + body

        elif func_id == 0x0D:  # startTelemetry
            s.tlm_started = True
            s.tlm_start_time = time.time()
            # payload: byte 0 = instance_id, bytes 1-2 = hold_time_sec (uint16 LE)
            if len(payload) >= 3:
                s.tlm_hold_time_sec = int.from_bytes(payload[1:3], 'little')
            else:
                s.tlm_hold_time_sec = 0
            return hdr + _result(SUCCESS)

        elif func_id == 0x0E:  # stopTelemetry
            s.tlm_started = False
            return hdr + _result(SUCCESS)

        return hdr + _result(ERROR)

    # ==================== Beacons ====================

    def _handle_beacons(self, proto_id, func_id, payload) -> bytearray:
        hdr = _fp_header(proto_id, func_id)
        s = self.state

        if func_id == 0x00:  # getBeaconGeneralConfig
            body = bytearray()
            body += _le('B', s.bcn_enabled)
            body += _le('B', s.bcn_chunk_transfer)
            body += _le('I', s.bcn_tx_period)
            body += _le('I', s.bcn_inter_frame)
            return hdr + body

        elif func_id == 0x01:  # setBeaconGeneralConfig
            if len(payload) >= 10:
                s.bcn_enabled = payload[0]
                s.bcn_chunk_transfer = payload[1]
                s.bcn_tx_period = int.from_bytes(payload[2:6], 'little')
                s.bcn_inter_frame = int.from_bytes(payload[6:10], 'little')
            return hdr + _result(SUCCESS)

        elif func_id == 0x04:  # setActivePreset
            if payload:
                s.bcn_active_preset = payload[0]
            return hdr + _result(SUCCESS) + _le('B', 3)  # avail_presets_cnt

        elif func_id == 0x05:  # getActivePreset
            return hdr + _le('B', s.bcn_active_preset)

        elif func_id == 0x06:  # restoreActivePreset
            s.bcn_active_preset = 0
            return hdr + _result(SUCCESS)

        return hdr + _result(ERROR)
