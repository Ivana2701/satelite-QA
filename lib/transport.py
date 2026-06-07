"""
Транспортен слой за комуникация със сателитния OBC.

Архитектура:
    TransportBase (абстрактен) ── SerialTransport (UART/RS-232)
                                ── TcpTransport    (Ethernet/WiFi)
                                ── MockTransport   (симулация без хардуер)

Протокол за фреймиране:
    Всеки пакет се изпраща с 2-байтов length prefix (little-endian),
    последван от payload-а. Това позволява на приемащата страна да знае
    точно колко байта да прочете.

    [length: 2 bytes LE] [payload: N bytes]

FP Header (Function Protocol):
    Вътре в payload-а, първите 9 байта са FP Header:
    - u16 ProtoId   (2 bytes) — идентификатор на подсистемата (OBC=14, ConOps=16, ...)
    - u32 FuncId    (4 bytes) — идентификатор на командата/метода
    - u16 SeqId     (2 bytes) — sequence номер (за корелация заявка/отговор)
    - u8  ErrCode   (1 byte)  — код за грешка (0 = няма)
    Общо: 9 байта, little-endian

Използване:
    transport = create_transport(config)  # Фабричен метод от YAML конфиг
    transport.connect()
    response = transport.send_and_receive(request_bytes)
    transport.disconnect()
"""

import time
import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

# Размер на FP Header-а: u16(2) + u32(4) + u16(2) + u8(1) = 9 байта
FP_HEADER_SIZE = 9


class TransportBase(ABC):
    """Абстрактен базов клас за всички транспортни имплементации.

    Дефинира интерфейса, който всеки транспорт трябва да имплементира:
    connect(), disconnect(), send(), receive().

    send_and_receive() е convenience метод, който комбинира изпращане
    и получаване в една операция (синхронен request-response цикъл).
    """

    @abstractmethod
    def connect(self):
        pass

    @abstractmethod
    def disconnect(self):
        pass

    @abstractmethod
    def send(self, data: bytearray) -> None:
        pass

    @abstractmethod
    def receive(self, timeout: float = 5.0) -> bytearray:
        pass

    def send_and_receive(self, data: bytearray, timeout: float = 5.0) -> bytearray:
        """Изпрати заявка и изчакай отговор (синхронен request-response)."""
        self.send(data)
        return self.receive(timeout)


class SerialTransport(TransportBase):
    """Сериен (UART) транспорт за директна връзка с OBC.

    Използва pyserial за комуникация. Настройките по подразбиране
    са 115200 baud, 8N1 (8 data bits, no parity, 1 stop bit),
    което съответства на EnduroSat OBC UART конфигурацията.

    В clean room сценария, GSE компютърът се свързва към OBC
    през MAC dongle (USB-to-UART адаптер).
    """

    def __init__(self, port: str, baudrate: int = 115200, timeout: float = 5.0):
        self.port = port            # Напр. /dev/ttyUSB0 или COM3
        self.baudrate = baudrate    # Скорост на UART
        self.timeout = timeout      # Timeout за четене [секунди]
        self._serial = None         # pyserial обект (инициализира се при connect)

    def connect(self):
        """Отваря серийния порт и изчиства входния буфер."""
        import serial
        self._serial = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            timeout=self.timeout,
            bytesize=serial.EIGHTBITS,   # 8 data bits
            parity=serial.PARITY_NONE,   # Без parity
            stopbits=serial.STOPBITS_ONE, # 1 stop bit
        )
        # Изчистваме буфера от евентуални остатъчни данни
        self._serial.reset_input_buffer()
        logger.info(f"Connected to {self.port} @ {self.baudrate} baud")

    def disconnect(self):
        """Затваря серийния порт."""
        if self._serial and self._serial.is_open:
            self._serial.close()
            logger.info(f"Disconnected from {self.port}")

    def send(self, data: bytearray) -> None:
        """Изпраща данни с length prefix фреймиране.

        Формат на фрейма:
            [length: 2 bytes LE] — дължина на payload-а
            [payload: N bytes]   — FP Header + команден payload
        """
        if not self._serial or not self._serial.is_open:
            raise ConnectionError("Serial port not connected")
        length = len(data)
        # Добавяме 2-байтов length prefix (little-endian) преди payload-а
        frame = bytearray(length.to_bytes(2, byteorder='little')) + data
        self._serial.write(frame)
        self._serial.flush()  # Уверяваме се, че данните са изпратени физически
        logger.debug(f"TX ({length} bytes): {data.hex()}")

    def receive(self, timeout: float = 5.0) -> bytearray:
        """Получава отговор с length prefix фреймиране.

        1. Чете 2 байта (length prefix) — научава дължината на отговора
        2. Чете точно толкова байта (payload) — самият отговор
        3. Връща payload-а като bytearray
        """
        if not self._serial or not self._serial.is_open:
            raise ConnectionError("Serial port not connected")
        # Временно променяме timeout-а за тази операция
        old_timeout = self._serial.timeout
        self._serial.timeout = timeout
        try:
            # Стъпка 1: Четем length prefix (2 байта, little-endian)
            len_bytes = self._serial.read(2)
            if len(len_bytes) < 2:
                raise TimeoutError("Timeout waiting for response length")
            resp_len = int.from_bytes(len_bytes, byteorder='little')

            # Стъпка 2: Четем payload-а с точната дължина
            payload = self._serial.read(resp_len)
            if len(payload) < resp_len:
                raise TimeoutError(f"Timeout: expected {resp_len} bytes, got {len(payload)}")
            result = bytearray(payload)
            logger.debug(f"RX ({resp_len} bytes): {result.hex()}")
            return result
        finally:
            # Възстановяваме оригиналния timeout
            self._serial.timeout = old_timeout


class TcpTransport(TransportBase):
    """TCP транспорт за мрежова връзка с OBC.

    Използва се когато OBC е достъпно през Ethernet (напр. през GSE hub).
    Протоколът за фреймиране е идентичен със серийния — length prefix + payload.
    """

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.host = host        # IP адрес на OBC/GSE
        self.port = port        # TCP порт
        self.timeout = timeout  # Timeout за операции [секунди]
        self._socket = None     # TCP socket обект

    def connect(self):
        """Създава TCP връзка към OBC."""
        import socket
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.settimeout(self.timeout)
        self._socket.connect((self.host, self.port))
        logger.info(f"Connected to {self.host}:{self.port}")

    def disconnect(self):
        """Затваря TCP връзката."""
        if self._socket:
            self._socket.close()
            self._socket = None
            logger.info(f"Disconnected from {self.host}:{self.port}")

    def send(self, data: bytearray) -> None:
        """Изпраща данни с length prefix (идентично на серийния транспорт)."""
        if not self._socket:
            raise ConnectionError("TCP socket not connected")
        length = len(data)
        frame = bytearray(length.to_bytes(2, byteorder='little')) + data
        self._socket.sendall(frame)  # sendall гарантира изпращане на всички байтове
        logger.debug(f"TX ({length} bytes): {data.hex()}")

    def receive(self, timeout: float = 5.0) -> bytearray:
        """Получава отговор с length prefix фреймиране."""
        if not self._socket:
            raise ConnectionError("TCP socket not connected")
        self._socket.settimeout(timeout)
        # Четем length prefix (2 байта)
        len_bytes = self._recv_exact(2)
        resp_len = int.from_bytes(len_bytes, byteorder='little')
        # Четем payload-а
        payload = self._recv_exact(resp_len)
        result = bytearray(payload)
        logger.debug(f"RX ({resp_len} bytes): {result.hex()}")
        return result

    def _recv_exact(self, n: int) -> bytes:
        """Чете точно n байта от socket-а (TCP може да фрагментира данните)."""
        buf = b''
        while len(buf) < n:
            chunk = self._socket.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("Connection closed by remote")
            buf += chunk
        return buf


class MockTransport(TransportBase):
    """Mock транспорт с пълен stateful симулатор на сателита.

    Използва се за dry-run тестване без реален хардуер.
    Вътрешно създава MockSatelliteResponder, който симулира:
    - OBC: uptime, GPO портове, I2C pull-ups, reset counters, MAC адреси
    - ConOps: state machine (SAFE→IDLE→MISSION), thresholds
    - Telemetry: start/stop, message counting, hold-time auto-stop
    - Beacons: enable/disable, preset switching

    Всяка изпратена заявка се обработва от респондера и се връща
    побитово-точен FP Header отговор, идентичен на реалния хардуер.
    """

    def __init__(self):
        from .mock_satellite import MockSatelliteResponder
        self.connected = False
        self._last_request = None  # Последната изпратена заявка (за receive)
        self._responder = MockSatelliteResponder()  # Stateful симулатор

    def connect(self):
        self.connected = True
        logger.info("Mock transport connected (stateful simulator)")

    def disconnect(self):
        self.connected = False
        logger.info("Mock transport disconnected")

    def send(self, data: bytearray) -> None:
        """Запомня заявката за обработка при следващия receive()."""
        self._last_request = data
        logger.debug(f"Mock TX ({len(data)} bytes): {data.hex()}")

    def receive(self, timeout: float = 5.0) -> bytearray:
        """Обработва последната заявка през MockSatelliteResponder.

        Респондерът парсва FP Header-а от заявката, определя proto_id
        и func_id, и генерира подходящ отговор с правилна структура.
        """
        if self._last_request is None:
            raise TimeoutError("No request was sent")
        response = self._responder.process_request(self._last_request)
        logger.debug(f"Mock RX ({len(response)} bytes): {response.hex()}")
        return response

    @property
    def state(self):
        """Директен достъп до симулираното състояние на сателита.

        Използва се от тестовете за инспекция и промяна на вътрешното
        състояние (напр. симулиране на cold boot чрез промяна на boot_time).
        """
        return self._responder.state


def create_transport(config: dict) -> TransportBase:
    """Фабричен метод — създава подходящ транспорт от YAML конфигурация.

    Поддържани типове:
        'serial' — UART връзка (изисква pyserial)
        'tcp'    — TCP/IP мрежова връзка
        'mock'   — Симулация без хардуер (за dry-run)
    """
    conn = config['connection']
    conn_type = conn['type']
    if conn_type == 'serial':
        return SerialTransport(
            port=conn['serial_port'],
            baudrate=conn['baudrate'],
            timeout=conn['timeout_sec'],
        )
    elif conn_type == 'tcp':
        return TcpTransport(
            host=conn['tcp_host'],
            port=conn['tcp_port'],
            timeout=conn['timeout_sec'],
        )
    elif conn_type == 'mock':
        return MockTransport()
    else:
        raise ValueError(f"Unsupported transport type: {conn_type}")
