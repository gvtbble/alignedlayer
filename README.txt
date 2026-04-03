ALIGN Airdrop Eligibility Checker
==================================

Проверяет кошельки на eligibility дропа от Aligned Layer
https://community.alignedlayer.com/


УСТАНОВКА
---------
1. Установить Python 3.10+ (https://python.org)
   При установке поставить галку "Add Python to PATH"

2. Открыть терминал (cmd / PowerShell) в папке с чекером

3. Установить зависимости:
   pip install eth-account requests


НАСТРОЙКА
---------
1. Открыть keys.txt — вставить приватные ключи, по одному на строку
2. Открыть proxies.txt — вставить прокси, по одному на строку (опционально)

Форматы прокси:
   ip:port
   ip:port:user:pass
   user:pass@ip:port
   http://user:pass@ip:port
   socks5://user:pass@ip:port


ЗАПУСК
------
Базовый (без прокси):
   python checker.py keys.txt

С прокси:
   python checker.py keys.txt -p proxies.txt

С прокси + подробный лог:
   python checker.py keys.txt -p proxies.txt -v

Указать файл результатов:
   python checker.py keys.txt -p proxies.txt -o results.csv

Один ключ:
   python checker.py 0xYOUR_PRIVATE_KEY


ПАРАМЕТРЫ
---------
  keys.txt            Файл с приватными ключами
  -p proxies.txt      Файл с прокси (ротация по кругу)
  -o results.csv      Путь к CSV с результатами (по умолчанию results_<дата>.csv)
  -d 1.5              Задержка между проверками в секундах (по умолчанию 1.5)
  -r 2                Кол-во ретраев при ошибке (по умолчанию 2)
  -v                  Подробный лог (debug)


РЕЗУЛЬТАТЫ
----------
Сохраняются в CSV файл с колонками:
   address, eligible, status, amount, waves, details
