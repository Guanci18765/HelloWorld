"""Empfängt die Tastendrücke des Streamdecks per Bluetooth und führt sie unter Windows aus."""
import asyncio
import json
import queue
import subprocess
import threading
import webbrowser
from pathlib import Path

import comtypes
from bleak import BleakClient, BleakScanner
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
from pynput.keyboard import Controller, Key

CONFIG = json.loads((Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8"))
BLE_NAME = CONFIG["BLE_NAME"]
LINKS = CONFIG["LINKS"]
SCREENS = CONFIG["SCREENS"]

# Nordic UART Service (muss zum Sketch passen)
NUS_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # PC -> ESP32 (PING)
NUS_TX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # ESP32 -> PC (Befehle)
PING_SECONDS = 2  # Der Sketch trennt nach 6 s ohne PING

# Medientasten wirken immer auf das aktuelle Ausgabegerät
MEDIA_KEYS = {
    "CMD_VOL_DOWN": Key.media_volume_down,
    "CMD_VOL_UP": Key.media_volume_up,
    "CMD_PLAY": Key.media_play_pause,
}

# Windows Core Audio: Datenfluss und Rollen
SPEAKERS, MICROPHONE = 0, 1
MULTIMEDIA, CONSOLE, COMMUNICATIONS = 1, 0, 2
MUTE_TARGETS = {"CMD_MUTE": SPEAKERS, "CMD_MIC_MUTE": MICROPHONE}

keyboard = Controller()
active_screen = None


def default_endpoints(flow):
    """Lautstärkeregler des Standardgeräts und des Geräts für Anrufe, bei jedem Druck neu abgefragt."""
    enumerator = AudioUtilities.GetDeviceEnumerator()
    devices = {}
    for role in (MULTIMEDIA, CONSOLE, COMMUNICATIONS):
        device = enumerator.GetDefaultAudioEndpoint(flow, role)
        devices.setdefault(device.GetId(), device)
    return [
        device.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
        for device in devices.values()
    ]


def toggle_mute(flow):
    endpoints = default_endpoints(flow)
    muted = not endpoints[0].GetMute()
    for endpoint in endpoints:
        endpoint.SetMute(muted, None)


def toggle_screen(command):
    """Zeigt nur einen Monitor, ein zweiter Druck auf dieselbe Taste wieder beide."""
    global active_screen
    active_screen = None if active_screen == command else command
    mode = SCREENS[command] if active_screen else "extend"
    subprocess.run(["DisplaySwitch.exe", f"/{mode}"], check=False)


def handle_command(command):
    if command in MUTE_TARGETS:
        toggle_mute(MUTE_TARGETS[command])
    elif command in MEDIA_KEYS:
        keyboard.tap(MEDIA_KEYS[command])
    elif command in LINKS:
        webbrowser.open(LINKS[command])
    elif command in SCREENS:
        toggle_screen(command)
    else:
        print(f"Unbekannter Befehl: {command}")


def is_streamdeck(device, advertisement):
    name = advertisement.local_name or device.name or ""
    uuids = [uuid.lower() for uuid in advertisement.service_uuids or []]
    return name == BLE_NAME or NUS_SERVICE_UUID in uuids


async def receive_commands(commands):
    while True:
        try:
            print(f"Suche '{BLE_NAME}'...")
            device = await BleakScanner.find_device_by_filter(is_streamdeck, timeout=10)
            if device is None:
                continue

            buffer = ""

            def on_notify(_, data):
                nonlocal buffer
                *lines, buffer = (buffer + data.decode("utf-8", errors="ignore")).split("\n")
                for line in filter(None, map(str.strip, lines)):
                    commands.put(line)

            async with BleakClient(device) as client:
                await client.start_notify(NUS_TX_UUID, on_notify)
                print("Verbunden")
                while client.is_connected:
                    await client.write_gatt_char(NUS_RX_UUID, b"PING\n", response=False)
                    await asyncio.sleep(PING_SECONDS)
            print("Verbindung getrennt")
        except Exception as error:
            print(f"Bluetooth-Fehler: {error}")
        await asyncio.sleep(2)


def main():
    commands = queue.Queue()
    threading.Thread(target=lambda: asyncio.run(receive_commands(commands)), daemon=True).start()
    try:
        while True:
            try:
                command = commands.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                handle_command(command)
            except Exception as error:
                print(f"Fehler bei '{command}': {error}")
    except KeyboardInterrupt:
        print("Beendet")


if __name__ == "__main__":
    main()
