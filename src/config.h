#pragma once

// ---- Wi-Fi ----
#define WIFI_SSID "SkyNet"  // имя сети Wi-Fi, к которой подключается плата
#define WIFI_PASS "password" // пароль сети Wi-Fi

// ---- Лампа ----
#define LAMP_IP   "192.168.1.136"    // IP самой лампы Yeelight (не платы ESP32!). Закрепите его за лампой в роутере
#define LAMP_PORT 55443

// ---- Аккумулятор 18650 + TP4056 (схема в README, раздел "Battery: 18650 and TP4056") ----
#define BATT_ENABLED  1     // 0 - плата питается только от USB, батарея не измеряется
#define BATT_PIN      3     // середина делителя 100k/100k
#define BATT_SCALE    2.039f  // подстройка по мультиметру: текущий BATT_SCALE * U_мультиметра / U_на_странице
#define BATT_CHRG_PIN -1    // пин CHRG у TP4056 (например 20); -1 - не подключён

// ---- Веб-сервер ----
// Имя платы в списке клиентов роутера. Страница открывается по IP из монитора порта
#define WIFI_HOSTNAME "lamp"

// Пароль (токен) для /api/*. Пусто - без пароля. Страница спросит его один раз и запомнит в браузере,
// для curl: -H "X-Token: <токен>" или ?token=<токен>.
// ВНИМАНИЕ: этот файл лежит в git - не коммитьте настоящий токен (или задайте его в build_flags: -DAPI_TOKEN=\"...\").
#ifndef API_TOKEN
#define API_TOKEN ""
#endif
