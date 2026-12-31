# AxGram Full — динамические классы Android

Библиотеки используются только в Full. Для Android 8 и новее ClassProxy создаёт классы в памяти. На Android 6 и 7 остаётся прежний адаптер интерфейсов.

Код ClassProxy.java и extera_utils/_class_proxy.py адаптирован из [exteraGram](https://github.com/exteraSquad/exteraGram). Условия находятся в EXTERAGRAM_LICENSE и EXTERAGRAM_ADDITIONAL_TERMS.md в корне проекта.

## Файлы Maven Central и SHA-256

- [dexmaker-2.28.6.jar](https://repo.maven.apache.org/maven2/com/linkedin/dexmaker/dexmaker/2.28.6/dexmaker-2.28.6.jar) — fdb1d3632c66694ed4cd3445cd86da70286f93b55d613e30361abec6d23404ac
- [dalvik-dx-9.0.0_r3.jar](https://repo.maven.apache.org/maven2/com/jakewharton/android/repackaged/dalvik-dx/9.0.0_r3/dalvik-dx-9.0.0_r3.jar) — b29c1c21e52ed6238cd3fed39d880a17ecf2360118604548cea8821be6801e1c
- [mvel2-2.5.4.Final.jar](https://repo.maven.apache.org/maven2/org/mvel/mvel2/2.5.4.Final/mvel2-2.5.4.Final.jar) — ff817374505dab93804404d0413979bfe68ce2c6d4b2466d8354cec0835eb574

## ax-core.aar

ARM64. Базовые артефакты hook-core и LSPlant взяты из [exteraGram](https://github.com/exteraSquad/exteraGram/tree/b4d852f48f2734a0bee1a74a0939be621612262a/Tools/maven/com/exteragram/hook). Для проверки поместите shadowhook.aar и ld.lld.exe из NDK r29 с зависимостями рядом с verify-build.py, задайте EXTERAGRAM_ROOT и запустите скрипт с Python 3.11. Контрольные суммы входных файлов указаны в скрипте.
