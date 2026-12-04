# MSSQL Backup

Пакет Synology DSM для резервного копирования баз Microsoft SQL Server на NAS.

DSM 7.2 и новее, в том числе DS425+ (DSM 7.4). Интерфейс открывается окном рабочего стола DSM.

## Установка

1. Скачайте файл `.spk` из [релизов](https://github.com/GrafAtRuss/synology-mssql-backup/releases).
2. Центр пакетов → Установка вручную.
3. Запустите пакет. В мастере: подключение к SQL Server, выбор баз, папка на сервере и SMB-шара, папка на NAS, расписание, ротация.

SQL Server пишет `.bak` в локальную папку (например `C:\SQLBackups`). NAS забирает файл по SMB. UNC в команде `BACKUP` не используется.

`sqlcmd` входит в пакет (linux-amd64 и linux-arm64). Отдельно ставить его не нужно. Расписание выполняет служба пакета, планировщик DSM не требуется.

Пользователь пакета `MSSQLBackup` должен иметь право записи в выбранную общую папку.

## Сборка

Каталог пакета: `INFO`, `PACKAGE_ICON*.PNG`, `conf/`, `scripts/`, `ui/`, `bin/`.

```sh
tar -czf package.tgz bin ui
tar -cf MSSQLBackup.spk INFO package.tgz scripts conf PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG
```

## Автор

Ермаков Алексей Сергеевич, ИП Ермаков А.С.  
https://ип-ермаков.рф · info@ip-ermakov.ru · +7-991-866-1848

## Описание и требования

Резервное копирование и восстановление баз Microsoft SQL Server. Задание выполняет BACKUP DATABASE в папку на сервере SQL, забирает файл по SMB и хранит архив .bak.gz. Одно задание — одна база. Есть пауза и отмена. Без лицензии доступно одно задание. Минимум: DSM 7.2 или новее, процессор 64-бит, Python 3 из DSM или пакет Python 3, около 1 ГБ свободной памяти, 50 МБ под пакет плюс место под архивы, сеть до SQL Server и шара SMB с правом чтения файла копии. Архитектуры x86_64: geminilake, geminilakenk, apollolake, braswell, avoton, denverton, broadwell, broadwellnk, broadwellntbap, grantley, purley, epyc7002, r1000, r1000nk, v1000, v1000nk, kvmx64 (Virtual DSM), dockerx64 (Docker DSM). Архитектуры aarch64: rtd1296, rtd1619b, armada37xx. Модели этих архитектур, не только проверенные: DS425+, DS225+, FS200T, DS224+, DS423+, DS220+, DS420+, DS720+, DS920+, DS1520+, DVA1622, DS218+, DS418play, DS718+, DS918+, DS1019+, DS620slim, DS916+, DS716+, DS216+, DS416play, DS1817+, DS1517+, RS1219+, RS818+, DS1618+, DS1819+, DS2419+, RS820+, RS2418+, RS2818RP+, DVA3219, DVA3221, DS3617xs, RS3617xs+, RS18017xs+, RS4017xs+, DS3018xs, RS1619xs+, FS1018, FS3400, FS2017, SA3200D, SA3400D, FS3017, FS6400, SA6400, HD6500, DS923+, DS723+, DS725+, DS1522+, RS422+, DS1621+, DS1821+, DS2422+, RS1221+, RS822+, RS2421+, RS2821RP+, DS1823xs+, RS2423+, FS2500, DS925+, DS1525+, DS1825+, Virtual DSM, Docker DSM, DS420j, DS220j, DS418, DS418j, DS218, DS218play, DS118, RS819, DS223, DS223j, DS423, DS224, DS124, DS120j, DS119j и другие модели перечисленных архитектур, если на них установлен DSM 7.2 или новее. 32-битные платформы (armada38x, alpine, monaco, evansport) и PowerPC не поддерживаются. Проверено на DS425+ (geminilake) и DS418play (rtd1296). Остальные модели списка этой сборкой поддерживаются, но на них пакет отдельно не гонялся. Автор: Ермаков Алексей Сергеевич (ИП Ермаков А.С.).

## Документы

- [Пользовательское соглашение](docs/eula.html)
- [Политика конфиденциальности](docs/privacy.html)
- [EULA, English](docs/eula.en.html)
- [Privacy policy, English](docs/privacy.en.html)

Те же файлы входят в пакет: каталог `ui/legal` и страницы справки.
