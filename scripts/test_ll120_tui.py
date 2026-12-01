#!/usr/bin/env python3
"""TUI LL120. Run beside test-led-ventole.py (home) or test_ll120_leds.py (repo)."""
import curses
import fcntl
import importlib.util
import json
from pathlib import Path
import signal
import sys
import time


def load_driver():
    root = Path(__file__).resolve().parent
    for name in ('test-led-ventole.py', 'test_ll120_leds.py'):
        path = root / name
        if path.is_file():
            spec = importlib.util.spec_from_file_location('ll120_driver', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError('Script test-led-ventole.py mancante nella stessa cartella')


def interface(screen, driver, sdk, controller):
    curses.curs_set(0)
    screen.keypad(True)
    screen.timeout(40)
    led, color = 0, 0
    mode = 'manuale'
    delay = .6
    next_tick = time.monotonic() + delay
    last_frame = None
    if curses.has_colors():
        curses.start_color()
        for number, foreground in enumerate((curses.COLOR_RED, curses.COLOR_GREEN, curses.COLOR_BLUE), 1):
            curses.init_pair(number, foreground, curses.COLOR_BLACK)

    def line(y, text, attr=0):
        height, width = screen.getmaxyx()
        if y < height - 1 and width > 1:
            screen.addnstr(y, 1, text, width - 2, attr)

    while True:
        frame = (None, color) if mode == 'spento' else (led, color)
        if frame != last_frame:
            sdk.frame(controller, frame[0], driver.COLORS[color][1])
            last_frame = frame
        screen.erase()
        line(1, 'TEST LED CORSAIR LL120', curses.A_BOLD)
        line(3, f'VENTOLA {led // 16 + 1} / 6     LED {led % 16 + 1:02d} / 16     indice {led}')
        area = 'CENTRO' if led % 16 < 4 else 'ANELLO'
        line(4, f'{area}   Modalita: {mode}   Intervallo: {delay:.1f} s')
        label = 'SPENTO' if mode == 'spento' else driver.COLORS[color][0]
        attr = curses.color_pair(color + 1) if curses.has_colors() and mode != 'spento' else 0
        line(6, label, attr | curses.A_BOLD)
        line(8, 'Sinistra / Destra   LED precedente / successivo (anche tra ventole)')
        line(9, 'Su / Giu           Ventola precedente / successiva, stesso LED')
        line(10, '1..6               Seleziona ventola')
        line(11, 'Home / End         Primo / ultimo LED della ventola')
        line(13, 'R / G / B          Colore manuale')
        line(14, 'Spazio             RGB automatico sul LED selezionato / pausa')
        line(15, 'A                  Scansione: RGB, poi LED successivo, da 1 a 6')
        line(16, '0                  Spegni tutti i LED delle ventole')
        line(17, '+ / -              Aumenta / diminuisci intervallo')
        line(18, 'Q / Esc            Esci e ripristina il controllo normale')
        line(20, 'Un solo LED acceso alla volta. Solo uscita RGB port0 del Commander.')
        screen.refresh()
        key = screen.getch()
        now = time.monotonic()
        if key in (ord('q'), ord('Q'), 27):
            return
        if key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            led = (led + (1 if key == curses.KEY_RIGHT else -1)) % 96
            if mode == 'spento':
                mode = 'manuale'
            next_tick = now + delay
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            led = (led + (16 if key == curses.KEY_DOWN else -16)) % 96
            if mode == 'spento':
                mode = 'manuale'
            next_tick = now + delay
        elif ord('1') <= key <= ord('6'):
            led = (key - ord('1')) * 16 + led % 16
            mode = 'manuale'
        elif key in (curses.KEY_HOME, curses.KEY_END):
            led = led // 16 * 16 + (15 if key == curses.KEY_END else 0)
            mode = 'manuale'
        elif key in map(ord, 'rRgGbB'):
            color = {'r': 0, 'g': 1, 'b': 2}[chr(key).lower()]
            mode = 'manuale'
        elif key == ord(' '):
            mode = 'manuale' if mode in ('RGB automatico', 'scansione') else 'RGB automatico'
            next_tick = now + delay
        elif key in (ord('a'), ord('A')):
            mode = 'scansione'
            next_tick = now + delay
        elif key == ord('0'):
            mode = 'spento'
        elif key in (ord('+'), ord('='), ord('-')):
            delay = round(max(.2, min(5, delay + (-.1 if key == ord('-') else .1))), 1)
            next_tick = now + delay
        elif key == -1 and mode in ('RGB automatico', 'scansione') and now >= next_tick:
            color = (color + 1) % 3
            if mode == 'scansione' and color == 0:
                led = (led + 1) % 96
            next_tick = now + delay


def main():
    driver = load_driver()
    driver.STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(str(driver.STATE) + '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if driver.STATE.exists():
            raise RuntimeError('Test precedente interrotto: esegui ~/test-led-ventole.py --restore')
        device = driver.api('devices/' + driver.SERIAL)['device']
        profile = device['DeviceProfile']
        hub = profile['ExternalHubs']['0']
        if hub['ExternalHubDeviceType'] != 2 or hub['ExternalHubDeviceAmount'] != 6:
            raise RuntimeError('Servono sei LL120 su port0')
        if any(h['ExternalHubDeviceAmount'] for k, h in profile['ExternalHubs'].items() if k != '0'):
            raise RuntimeError('Port1 occupata: test annullato')
        if profile['OpenRGBIntegration']:
            raise RuntimeError('Commander gia controllato da un client RGB esterno')
        saved = {k: profile[k] for k in ('RGBCluster', 'OpenRGBIntegration')}
        sdk = driver.SDK()
        controller = None
        driver.STATE.write_text(json.dumps(saved))
        try:
            if saved['RGBCluster']:
                driver.set_flag('setCluster', False)
            driver.set_flag('setOpenRgbIntegration', True)
            time.sleep(.3)
            controller = sdk.commander()
            sdk.frame(controller)
            curses.wrapper(interface, driver, sdk, controller)
        finally:
            try:
                if controller is not None:
                    sdk.frame(controller)
                    time.sleep(.1)
            finally:
                try:
                    sdk.close()
                finally:
                    driver.restore(saved)


def interrupted(signum, frame):
    raise KeyboardInterrupt


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except KeyboardInterrupt:
        print('Interrotto.')
    except Exception as error:
        print(f'Errore: {error}', file=sys.stderr)
        sys.exit(1)
