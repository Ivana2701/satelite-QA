"""
Базов клас за всички тестови suite-ове.

Предоставя:
    - _run_test(): Обвивка за изпълнение на тест с timing и error handling
    - _record(): Записва резултат (PASS/FAIL/ERROR/SKIP) в списъка с резултати
    - assert_*(): Помощни методи за проверки (success, equal, greater, in_range)
    - run_all(): Автоматично открива и изпълнява всички методи с prefix 'test_'

Шаблон за тест:
    def test_001_something(self):
        def _test():
            resp = self.client.obc_get_uptime()
            self.assert_greater(resp['uint32__uptime'], 0)
        self._run_test("TC-XXX-001", "Test Name", _test)

    _run_test обработва:
    - AssertionError → статус FAIL (тестът не мина)
    - Exception → статус ERROR (неочаквана грешка)
    - Без грешка → статус PASS
"""

import time
import logging
from lib.satellite_client import SatelliteClient
from lib.report import TestResult

logger = logging.getLogger(__name__)


class BaseTestSuite:
    """Базов клас за всички сателитни тестови suite-ове.

    Всеки наследник (OBCTestSuite, ConOpsTestSuite, ...) дефинира
    методи test_NNN_xxx(), които се изпълняват автоматично от run_all().
    """

    SUITE_PREFIX = "TC"  # Префикс за test ID-тата (напр. "TC-OBC")

    def __init__(self, client: SatelliteClient, config: dict):
        self.client = client       # Клиент за комуникация с OBC
        self.config = config       # YAML конфигурация
        self.results: list[TestResult] = []  # Натрупани резултати

    def run_all(self) -> list[TestResult]:
        """Открива и изпълнява всички тестови методи (по азбучен ред).

        Конвенция: методите трябва да започват с 'test_' и да са номерирани
        (test_001_xxx, test_002_yyy) за да се изпълняват в определен ред.
        """
        test_methods = [m for m in dir(self) if m.startswith('test_')]
        test_methods.sort()  # Сортираме за предсказуем ред на изпълнение
        for method_name in test_methods:
            method = getattr(self, method_name)
            if callable(method):
                logger.info(f"--- Running {method_name} ---")
                method()
        return self.results

    def _record(self, test_id: str, name: str, status: str,
                expected: str = "", actual: str = "",
                details: str = "", duration: float = 0.0):
        """Записва резултат от тест в списъка и логва го.

        Символи в лога: [+] PASS, [!] FAIL, [X] ERROR, [-] SKIP
        """
        result = TestResult(
            test_id=test_id,
            name=name,
            status=status,
            expected=expected,
            actual=actual,
            details=details,
            duration_sec=duration,
        )
        self.results.append(result)
        symbol = {"PASS": "+", "FAIL": "!", "ERROR": "X", "SKIP": "-"}
        logger.info(f"  [{symbol.get(status, '?')}] {test_id}: {name} -> {status}")

    def _run_test(self, test_id: str, name: str, test_func):
        """Изпълнява тестова функция с автоматичен timing и error handling.

        Три възможни изхода:
        - test_func() завършва без грешка → PASS
        - test_func() хвърля AssertionError → FAIL (тестът не мина)
        - test_func() хвърля друга Exception → ERROR (неочаквана грешка)
        """
        start = time.time()
        try:
            test_func()
        except AssertionError as e:
            # Assertion грешка = тестът не мина (FAIL)
            duration = time.time() - start
            self._record(test_id, name, TestResult.FAIL,
                         details=str(e), duration=duration)
            return
        except Exception as e:
            # Всяка друга грешка = неочакван проблем (ERROR)
            duration = time.time() - start
            self._record(test_id, name, TestResult.ERROR,
                         details=f"{type(e).__name__}: {e}", duration=duration)
            return
        # Ако няма грешка = тестът мина (PASS)
        duration = time.time() - start
        self._record(test_id, name, TestResult.PASS, duration=duration)

    # ==================== Помощни assertion методи ====================
    # Тези методи хвърлят AssertionError при неуспех,
    # което _run_test() улавя и записва като FAIL.

    def assert_success(self, response: dict, msg: str = ""):
        """Проверява дали отговорът съдържа StandardResult.SUCCESS (0)."""
        val = self.client.get_result_value(response)
        assert val == 0, f"Expected SUCCESS(0), got {val}. {msg}"

    def assert_equal(self, actual, expected, msg: str = ""):
        """Проверява точно съвпадение на стойности."""
        assert actual == expected, f"Expected {expected}, got {actual}. {msg}"

    def assert_greater(self, actual, threshold, msg: str = ""):
        """Проверява дали стойността е по-голяма от праг."""
        assert actual > threshold, f"Expected > {threshold}, got {actual}. {msg}"

    def assert_in_range(self, actual, low, high, msg: str = ""):
        """Проверява дали стойността е в интервал [low, high]."""
        assert low <= actual <= high, f"Expected {low}..{high}, got {actual}. {msg}"
