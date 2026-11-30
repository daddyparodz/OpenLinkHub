#!/usr/bin/env python3
"""LL120: ventole 1..6, LED 1..16, rosso -> verde -> blu. Solo RGB Commander.

Esempi:
  python3 ~/test-led-ventole.py
  python3 ~/test-led-ventole.py --delay 1 --fan 4 5 6
  python3 ~/test-led-ventole.py --restore  # dopo kill -9 / interruzione elettrica

Richiede OpenLinkHub attivo e enableOpenRGBTargetServer=true su localhost.
Non invia comandi a RAM, K95, Kraken o motori. Ctrl+C ripristina il controllo.
"""
import argparse
import fcntl
import json
from pathlib import Path
import signal
import socket
import struct
import sys
import time
import urllib.request

SERIAL = '060500A503020E09'
API = 'http://127.0.0.1:27003/api/'
STATE = Path.home() / '.local/state/openlinkhub-led-test.json'
COLORS = [('ROSSO', (255, 0, 0)), ('VERDE', (0, 255, 0)), ('BLU', (0, 0, 255))]


def api(path, body=None):
    request = urllib.request.Request(API + path)
    if body is not None:
        request = urllib.request.Request(API + path, data=json.dumps(body).encode(),
                                        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=5) as response:
        data = json.load(response)
    if body is not None and data.get('status') != 1:
        raise RuntimeError(data)
    return data


def set_flag(name, enabled):
    api('color/' + name, {'deviceId': SERIAL, 'mode': int(enabled)})


def restore(saved):
    # These settings are mutually exclusive. Clear both before restoring.
    current = api('devices/' + SERIAL)['device']['DeviceProfile']
    if current['OpenRGBIntegration']:
        set_flag('setOpenRgbIntegration', False)
    if current['RGBCluster']:
        set_flag('setCluster', False)
    if saved['RGBCluster']:
        set_flag('setCluster', True)
    elif saved['OpenRGBIntegration']:
        set_flag('setOpenRgbIntegration', True)
    STATE.unlink(missing_ok=True)
    print('Controllo RGB precedente ripristinato.', flush=True)


class SDK:
    def __init__(self):
        config = json.loads(Path('/opt/OpenLinkHub/config.json').read_text())
        self.sock = socket.create_connection(('127.0.0.1', config['openRGBPort']), timeout=5)

    def close(self):
        self.sock.close()

    def send(self, device, opcode, data=b''):
        self.sock.sendall(struct.pack('<4sIII', b'ORGB', device, opcode, len(data)) + data)

    def read(self, length):
        result = bytearray()
        while len(result) < length:
            block = self.sock.recv(length - len(result))
            if not block:
                raise RuntimeError('Connessione SDK interrotta')
            result.extend(block)
        return bytes(result)

    def request(self, device, opcode):
        self.send(device, opcode)
        while True:
            magic, target, reply, length = struct.unpack('<4sIII', self.read(16))
            if magic != b'ORGB' or length > 2**20:
                raise RuntimeError('Risposta SDK non valida')
            payload = self.read(length)
            if reply == opcode and target == device:
                return payload

    def commander(self):
        count, = struct.unpack('<I', self.request(0, 0))
        matches = []
        for index in range(count):
            payload = self.request(index, 1)
            if (SERIAL + '-0').encode() + b'\0' in payload:
                matches.append(index)
        if len(matches) != 1:
            raise RuntimeError(f'Controller RGB port0 non univoco: {matches}')
        return matches[0]

    def frame(self, controller, led=None, color=(0, 0, 0)):
        values = bytearray(96 * 4)
        if led is not None:
            values[led * 4:led * 4 + 3] = bytes(color)
        payload = struct.pack('<IH', 6 + len(values), 96) + values
        self.send(controller, 1050, payload)


def interrupted(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--delay', type=float, default=0.6, help='secondi per colore (default 0.6)')
    parser.add_argument('--fan', type=int, nargs='+', choices=range(1, 7), default=list(range(1, 7)))
    parser.add_argument('--restore', action='store_true')
    parser.add_argument('--dry-run', action='store_true', help='mostra il piano senza inviare colori')
    args = parser.parse_args()
    if not 0.15 <= args.delay <= 30:
        parser.error('--delay deve essere compreso fra 0.15 e 30')
    fans = sorted(set(args.fan))
    if args.dry_run:
        print(f'Ventole {fans}, 16 LED ciascuna, ROSSO/VERDE/BLU, {args.delay}s per colore')
        print(f'{len(fans)*48} colori; durata colori {len(fans)*48*args.delay:.1f}s')
        return
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(str(STATE) + '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            restore(json.loads(STATE.read_text()))
            return
        if STATE.exists():
            raise RuntimeError('Test precedente interrotto. Esegui prima --restore.')
        device = api('devices/' + SERIAL)['device']
        profile = device['DeviceProfile']
        hub = profile['ExternalHubs']['0']
        if hub['ExternalHubDeviceType'] != 2 or hub['ExternalHubDeviceAmount'] != 6:
            raise RuntimeError('La configurazione deve contenere sei LL120 su port0')
        if any(h['ExternalHubDeviceAmount'] for k, h in profile['ExternalHubs'].items() if k != '0'):
            raise RuntimeError('Port1 occupata: interrompo per non modificare altri LED')
        if profile['OpenRGBIntegration']:
            raise RuntimeError('Commander già controllato da un client RGB esterno')
        saved = {k: profile[k] for k in ('RGBCluster', 'OpenRGBIntegration')}
        STATE.write_text(json.dumps(saved))
        sdk = None
        controller = None
        try:
            # Connect before changing control flags, so a missing server is harmless.
            sdk = SDK()
            if saved['RGBCluster']:
                set_flag('setCluster', False)
            set_flag('setOpenRgbIntegration', True)
            time.sleep(.3)
            controller = sdk.commander()
            sdk.frame(controller)
            print('Inizio fra 5 secondi. Ctrl+C interrompe e ripristina.', flush=True)
            time.sleep(5)
            for fan in fans:
                print(f'\nVENTOLA {fan} — LED 1..4 centro, 5..16 anello', flush=True)
                for local in range(16):
                    for name, color in COLORS:
                        print(f'Ventola {fan}/6 | LED {local+1:02d}/16 | {name}', flush=True)
                        sdk.frame(controller, (fan - 1) * 16 + local, color)
                        time.sleep(args.delay)
                sdk.frame(controller)
                time.sleep(.5)
            print('\nTest completato.', flush=True)
        finally:
            try:
                if sdk is not None:
                    try:
                        if controller is not None:
                            sdk.frame(controller)
                            time.sleep(.1)
                    finally:
                        sdk.close()
            finally:
                restore(saved)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except KeyboardInterrupt:
        print('\nInterrotto.', file=sys.stderr)
        sys.exit(130)
    except Exception as error:
        print(f'Errore: {error}', file=sys.stderr)
        sys.exit(1)
