#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>

// ---------- Hier anpassen ----------
// Taster: GPIO -> GND. Beide Listen haben dieselbe Reihenfolge (Taste 1 bis 8).
const int buttonPins[] = {4, 5, 6, 7, 9, 11, 10, 12};
const char* buttonCommands[] = {
  "CMD_MIC_MUTE", // Taste 1, GPIO 4: Mikrofon stumm
  "CMD_MUTE",     // Taste 2, GPIO 5: Ton stumm
  "CMD_VOL_DOWN", // Taste 3, GPIO 6: Leiser (halten = weiter)
  "CMD_VOL_UP",   // Taste 4, GPIO 7: Lauter (halten = weiter)
  "CMD_STUDIP",   // Taste 5, GPIO 9: Stud.IP
  "CMD_YOUTUBE",  // Taste 6, GPIO 11: YouTube
  "CMD_SCREEN2",  // Taste 7, GPIO 10: nur Monitor 2
  "CMD_SCREEN1"   // Taste 8, GPIO 12: nur Monitor 1
};
// -----------------------------------

const int numButtons = sizeof(buttonPins) / sizeof(buttonPins[0]);
static_assert(sizeof(buttonCommands) / sizeof(buttonCommands[0]) == sizeof(buttonPins) / sizeof(buttonPins[0]),
              "buttonPins und buttonCommands muessen gleich lang sein");

// Ein Zustand zaehlt erst, wenn er so lange stabil ist (gegen Prellen).
const unsigned long DEBOUNCE_MS = 40;
bool rawPressed[numButtons];
bool pressed[numButtons];
unsigned long rawSince[numButtons];

// Lautstaerke-Tasten wiederholen beim Halten.
const unsigned long REPEAT_START_MS = 500;
const unsigned long REPEAT_MS = 100;
unsigned long nextRepeat[numButtons];

#define BLE_NAME     "StreamDeck"
#define SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
#define RX_UUID      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
#define TX_UUID      "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"

BLEServer* bleServer = nullptr;
BLECharacteristic* txChar = nullptr;
volatile bool bleConnected = false;
volatile bool restartAdvertising = false;
volatile unsigned long lastPing = 0;
const unsigned long PING_TIMEOUT_MS = 6000;  // Der PC sendet alle 2 s PING

// Ausgabe auf beiden USB-Buchsen (nativ und UART).
void logLine(const char* text) {
  Serial.println(text);
#if ARDUINO_USB_CDC_ON_BOOT
  Serial0.println(text);
#endif
}

class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer* s) override {
    lastPing = millis();
    bleConnected = true;
  }
  void onDisconnect(BLEServer* s) override {
    bleConnected = false;
    restartAdvertising = true;
  }
};

class RxCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic* c) override {
    lastPing = millis();
  }
};

void setupBLE() {
  BLEDevice::init(BLE_NAME);
  bleServer = BLEDevice::createServer();
  bleServer->setCallbacks(new ServerCallbacks());

  BLEService* service = bleServer->createService(SERVICE_UUID);

  txChar = service->createCharacteristic(TX_UUID, BLECharacteristic::PROPERTY_NOTIFY);
  txChar->addDescriptor(new BLE2902());

  BLECharacteristic* rxChar = service->createCharacteristic(
    RX_UUID, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  rxChar->setCallbacks(new RxCallbacks());

  service->start();

  BLEAdvertising* adv = BLEDevice::getAdvertising();
  adv->addServiceUUID(SERVICE_UUID);
  adv->setScanResponse(true);
  BLEDevice::startAdvertising();
}

bool repeats(int i) {
  return strncmp(buttonCommands[i], "CMD_VOL_", 8) == 0;
}

void sendLine(const char* text) {
  String msg = String(text) + "\n";
  txChar->setValue((uint8_t*)msg.c_str(), msg.length());
  txChar->notify();
}

void setup() {
  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT
  Serial0.begin(115200);
#endif
  for (int i = 0; i < numButtons; i++) {
    pinMode(buttonPins[i], INPUT_PULLUP);
  }
  setupBLE();
  logLine("BLE bereit, warte auf PC...");
}

void loop() {
  if (restartAdvertising) {
    restartAdvertising = false;
    delay(300);
    BLEDevice::startAdvertising();
  }

  // Verbindung ohne PING vom PC trennen, damit er sich neu verbinden kann
  bool pingOk = millis() - lastPing <= PING_TIMEOUT_MS;
  static unsigned long lastDropTry = 0;
  if (bleConnected && !pingOk && millis() - lastDropTry > 2000) {
    lastDropTry = millis();
    bleServer->disconnect(bleServer->getConnId());
  }

  bool linkOk = bleConnected && pingOk;
  static bool lastLinkOk = false;
  if (linkOk != lastLinkOk) {
    lastLinkOk = linkOk;
    logLine(linkOk ? "Bridge verbunden" : "Bridge getrennt");
  }

  for (int i = 0; i < numButtons; i++) {
    bool now = digitalRead(buttonPins[i]) == LOW;
    if (now != rawPressed[i]) {
      rawPressed[i] = now;
      rawSince[i] = millis();
    }
    if (rawPressed[i] != pressed[i] && millis() - rawSince[i] >= DEBOUNCE_MS) {
      pressed[i] = rawPressed[i];
      if (pressed[i]) {
        logLine(buttonCommands[i]);
        if (linkOk) sendLine(buttonCommands[i]);
        nextRepeat[i] = millis() + REPEAT_START_MS;
      }
    } else if (pressed[i] && rawPressed[i] && repeats(i) && (long)(millis() - nextRepeat[i]) >= 0) {
      nextRepeat[i] = millis() + REPEAT_MS;
      if (linkOk) sendLine(buttonCommands[i]);
    }
  }

  delay(5);
}
