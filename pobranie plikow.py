#!/usr/bin/env python3
# FRUIT SLOTS - retro maszyna losujaca
# Raspberry Pi 3B+ + ekran Waveshare 5" 800x480 (DPI, bez dotyku)
#
# Sterowanie (przycisk fizyczny albo klawiatura):
#   przycisk 2 / W      = wlacz maszyne; gdy jest wlaczona - WYLACZA CALY PROGRAM
#   przycisk 1 / SPACJA = losuj
#   ESC                 = wylacza caly program
#   S                   = linie CRT
# Test na komputerze (w oknie):  python3 slot_machine.py --okno

import math
import os
import random
import sys

import pygame

W, H = 800, 480            # rozdzielczosc ekranu
LW, LH = 400, 240          # rysujemy w mniejszej rozdzielczosci i powiekszamy x2 (pikselowy styl)
FPS = 30

# ---------- Fizyczne przyciski (opcjonalne) ----------
# Przycisk podlaczasz miedzy pin GPIO a GND (rezystor podciagajacy jest wewnetrzny).
# UWAGA: ekran DPI zajmuje wiele pinow - wybierz piny wolne wg schematu Waveshare.
# Ustaw na None, jesli nie uzywasz przyciskow fizycznych.
PIN_WLACZ = 23   # BCM, fizyczny pin 16
PIN_LOSUJ = 24   # BCM, fizyczny pin 18

try:
    from gpiozero import Button
except ImportError:
    Button = None

# Czy wylaczenie programu ma tez wylaczyc caly Raspberry Pi (shutdown)?
# Uwaga: dziala tylko, gdy uzytkownik moze wykonac "sudo shutdown" bez hasla
# (na Raspberry Pi OS domyslnie tak jest).
WYLACZ_RASPBERRY = False

# Czy rysowac na ekranie przyciski arcade z podpowiedziami (LOSUJ / WLACZ)?
POKAZ_PRZYCISKI = False

# ---------- Paleta retro ----------
OUT = (35, 18, 30)
ZLOTO = (255, 200, 40)
BIALY = (245, 240, 225)
CZERWONY = (230, 50, 50)
KREM = (238, 228, 192)
SZARY = (110, 100, 90)

# ---------- Stany ----------
OFF, IDLE, SPIN, WIN, LOSE = range(5)

# ---------- Bebny ----------
CELL = 80                  # wysokosc jednej komorki bebna
SPEED = 12.0               # komorek na sekunde podczas krecenia
STRIP = [0, 2, 4, 1, 5, 3]  # kolejnosc owocow na bebnie
BEBNY = [pygame.Rect(60 + i * 96, 54, 88, 100) for i in range(3)]
PAYLINE_Y = 104


# ---------- Pixel-art owoce (rysowane na 24x24, potem powiekszane) ----------
def _sprite():
    return pygame.Surface((24, 24), pygame.SRCALPHA)


def _disk(s, x, y, r, kol):
    pygame.draw.circle(s, OUT, (x, y), r + 1)
    pygame.draw.circle(s, kol, (x, y), r)


def spr_wisnia():
    s = _sprite()
    brazowy = (120, 75, 30)
    pygame.draw.line(s, brazowy, (8, 15), (13, 4))
    pygame.draw.line(s, brazowy, (16, 16), (13, 4))
    pygame.draw.rect(s, OUT, (13, 1, 7, 4))
    pygame.draw.rect(s, (60, 180, 70), (14, 2, 5, 2))
    _disk(s, 8, 17, 5, (215, 25, 45))
    _disk(s, 16, 17, 5, (215, 25, 45))
    pygame.draw.line(s, (255, 190, 200), (6, 15), (7, 15))
    pygame.draw.line(s, (255, 190, 200), (14, 15), (15, 15))
    return s


def spr_jablko():
    s = _sprite()
    pygame.draw.circle(s, OUT, (9, 14), 7)
    pygame.draw.circle(s, OUT, (15, 14), 7)
    pygame.draw.circle(s, (215, 35, 35), (9, 14), 6)
    pygame.draw.circle(s, (215, 35, 35), (15, 14), 6)
    pygame.draw.line(s, (120, 75, 30), (12, 9), (13, 4), 2)
    pygame.draw.rect(s, OUT, (13, 2, 7, 4))
    pygame.draw.rect(s, (60, 180, 70), (14, 3, 5, 2))
    pygame.draw.line(s, (255, 190, 190), (5, 12), (5, 14))
    return s


def spr_cytryna():
    s = _sprite()
    pygame.draw.ellipse(s, OUT, (1, 6, 22, 13))
    pygame.draw.ellipse(s, (255, 225, 50), (2, 7, 20, 11))
    s.set_at((0, 12), OUT)
    s.set_at((23, 12), OUT)
    pygame.draw.line(s, (255, 250, 170), (6, 9), (10, 9))
    pygame.draw.line(s, (255, 250, 170), (6, 10), (7, 10))
    pygame.draw.line(s, (215, 180, 25), (7, 16), (17, 16))
    return s


def spr_winogrona():
    s = _sprite()
    poz = [(7, 9), (12, 9), (17, 9), (9, 14), (15, 14), (12, 19)]
    pygame.draw.line(s, (120, 75, 30), (12, 2), (12, 6))
    pygame.draw.rect(s, OUT, (13, 1, 6, 4))
    pygame.draw.rect(s, (60, 180, 70), (14, 2, 4, 2))
    for x, y in poz:
        pygame.draw.circle(s, OUT, (x, y), 4)
    for x, y in poz:
        pygame.draw.circle(s, (125, 45, 165), (x, y), 3)
        s.set_at((x - 1, y - 1), (200, 150, 230))
    return s


def spr_arbuz():
    s = _sprite()
    c = (12, 6)
    pol = dict(draw_bottom_left=True, draw_bottom_right=True)
    pygame.draw.circle(s, OUT, c, 12, **pol)
    pygame.draw.circle(s, (35, 135, 55), c, 11, **pol)
    pygame.draw.circle(s, (160, 225, 130), c, 10, **pol)
    pygame.draw.circle(s, (225, 40, 60), c, 8, **pol)
    pygame.draw.line(s, OUT, (0, 6), (23, 6))
    for x, y in [(8, 10), (12, 12), (16, 10), (10, 14), (14, 14)]:
        pygame.draw.rect(s, (25, 20, 20), (x, y, 1, 2))
    return s


def spr_banan():
    s = _sprite()
    pts = [(3, 8), (5, 14), (9, 18), (14, 19), (19, 16), (22, 9),
           (19, 12), (14, 14), (9, 12), (6, 7)]
    pygame.draw.polygon(s, (255, 220, 50), pts)
    pygame.draw.polygon(s, OUT, pts, 1)
    pygame.draw.rect(s, (110, 70, 30), (3, 6, 3, 2))
    pygame.draw.rect(s, (110, 70, 30), (21, 7, 2, 2))
    pygame.draw.line(s, (255, 250, 170), (8, 15), (12, 17))
    return s


FABRYKI = [spr_wisnia, spr_jablko, spr_cytryna, spr_winogrona, spr_arbuz, spr_banan]


# ---------- Elementy dekoracyjne ----------
def zrob_tlo(bg, plate, stripe, ramka):
    s = pygame.Surface((LW, LH))
    s.fill(bg)
    pygame.draw.rect(s, plate, (14, 14, 372, 214))
    for y in range(14, 228, 4):
        pygame.draw.line(s, stripe, (14, y), (385, y))
    pygame.draw.rect(s, ramka, (14, 14, 372, 214), 2)
    pygame.draw.rect(s, OUT, (12, 12, 376, 218), 2)
    return s


def policz_zarowki():
    z = []
    for x in range(8, LW - 8, 12):
        z.append((x, 6))
    for y in range(18, LH - 6, 12):
        z.append((LW - 8, y))
    for x in range(LW - 20, 6, -12):
        z.append((x, LH - 8))
    for y in range(LH - 20, 6, -12):
        z.append((8, y))
    return z


ZAROWKI = policz_zarowki()


def main():
    pygame.init()
    okno = "--okno" in sys.argv
    if okno:
        ekran = pygame.display.set_mode((W, H))
    else:
        ekran = pygame.display.set_mode((W, H), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
    pygame.display.set_caption("Fruit Slots")
    zegar = pygame.time.Clock()
    low = pygame.Surface((LW, LH))

    nazwy = "dejavusansmono,couriernew,consolas,menlo,monospace"
    f_s = pygame.font.SysFont(nazwy, 12, bold=True)
    f_m = pygame.font.SysFont(nazwy, 16, bold=True)
    f_l = pygame.font.SysFont(nazwy, 24, bold=True)

    sprity = [pygame.transform.scale(f(), (72, 72)).convert_alpha() for f in FABRYKI]

    tlo = zrob_tlo((22, 14, 44), (96, 18, 38), (86, 14, 32), ZLOTO)
    tlo_win = zrob_tlo((70, 35, 0), (150, 40, 20), (130, 30, 15), BIALY)
    tlo_off = zrob_tlo((8, 8, 10), (20, 20, 24), (16, 16, 20), (60, 55, 40))

    # Cien na bebnach (efekt walca)
    cien = pygame.Surface((88, 100), pygame.SRCALPHA)
    for y in range(100):
        a = int(max(0.0, 1.0 - min(y, 99 - y) / 28.0) * 170)
        pygame.draw.line(cien, (0, 0, 0, a), (0, y), (87, y))
    cien = cien.convert_alpha()

    # Linie CRT
    linie = pygame.Surface((W, H), pygame.SRCALPHA)
    for y in range(1, H, 2):
        pygame.draw.line(linie, (0, 0, 0, 55), (0, y), (W, y))
    linie = linie.convert_alpha()
    crt = True

    btn_wlacz = pygame.Rect(72, 194, 120, 34)
    btn_losuj = pygame.Rect(232, 194, 130, 34)

    # Stan bebnow
    pos = [float(random.randrange(6)) for _ in range(3)]
    tryb = [0, 0, 0]               # 0 stoi, 1 kreci sie, 2 zatrzymuje sie
    stop_req = [0, 0, 0]
    wanted = [0, 0, 0]
    p0 = [0.0, 0.0, 0.0]
    cel = [0, 0, 0]
    t_start = [0, 0, 0]
    t_dlug = [1, 1, 1]
    wynik = [None, None, None]

    stan = OFF
    stan_start = 0

    def wlacz_wylacz():
        # Maszyna wylaczona -> wlacz. Maszyna wlaczona -> zamknij caly program.
        nonlocal stan, stan_start, dziala
        if stan != OFF:
            dziala = False
            return
        stan = IDLE
        for i in range(3):
            tryb[i] = 0
            wynik[i] = None
        stan_start = pygame.time.get_ticks()

    def losuj():
        nonlocal stan, stan_start
        if stan not in (IDLE, LOSE, WIN):
            return
        stan = SPIN
        t = pygame.time.get_ticks()
        stan_start = t
        for i in range(3):
            tryb[i] = 1
            stop_req[i] = t + 1200 + i * 700    # bebny staja po kolei
            wanted[i] = random.randrange(6)
            wynik[i] = None

    # Fizyczne przyciski GPIO (jesli sa dostepne)
    fiz_wlacz = fiz_losuj = None
    if Button is not None:
        try:
            if PIN_WLACZ is not None:
                fiz_wlacz = Button(PIN_WLACZ, pull_up=True, bounce_time=0.05)
            if PIN_LOSUJ is not None:
                fiz_losuj = Button(PIN_LOSUJ, pull_up=True, bounce_time=0.05)
        except Exception as blad:
            print("Brak przyciskow GPIO:", blad)
    poprz_wlacz = poprz_losuj = False

    # ---------- Pomocnicze rysowanie ----------
    def napis(font, txt, kol, poz, tryb_poz="center", cien_kol=None):
        if cien_kol is not None:
            t = font.render(txt, False, cien_kol)
            low.blit(t, t.get_rect(**{tryb_poz: (poz[0] + 1, poz[1] + 1)}))
        t = font.render(txt, False, kol)
        low.blit(t, t.get_rect(**{tryb_poz: poz}))

    def rysuj_zarowki(tr, t):
        for i, (x, y) in enumerate(ZAROWKI):
            if tr == "off":
                kol = (60, 45, 20)
            elif tr == "win":
                kol = ZLOTO if (i + t // 120) % 2 == 0 else CZERWONY
            else:
                tempo = 50 if tr == "spin" else 110
                kol = (255, 235, 120) if (i - t // tempo) % 4 == 0 else (110, 80, 20)
            pygame.draw.rect(low, kol, (x - 2, y - 2, 4, 4))

    def rysuj_beben(i, flash):
        box = BEBNY[i]
        pygame.draw.rect(low, KREM, box)
        low.set_clip(box)
        p = pos[i]
        baza = int(math.floor(p))
        for n in range(baza - 1, baza + 3):
            y = box.centery + (p - n) * CELL
            low.blit(sprity[STRIP[n % 6]], (box.centerx - 36, int(y) - 36))
        low.set_clip(None)
        low.blit(cien, box.topleft)
        kol = OUT
        if flash is not None:
            kol = flash
        pygame.draw.rect(low, kol, box, 2)

    def przycisk(cx, cy, kol):
        pygame.draw.circle(low, OUT, (cx, cy), 13)
        pygame.draw.circle(low, kol, (cx, cy), 11)
        pygame.draw.rect(low, BIALY, (cx - 6, cy - 7, 4, 2))

    msg_y = 181 if POKAZ_PRZYCISKI else 196
    dt = 0
    dziala = True
    while dziala:
        teraz = pygame.time.get_ticks()

        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                dziala = False
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    dziala = False
                elif e.key == pygame.K_w:
                    wlacz_wylacz()
                elif e.key == pygame.K_SPACE:
                    losuj()
                elif e.key == pygame.K_s:
                    crt = not crt
            elif e.type == pygame.MOUSEBUTTONDOWN:   # klikniecie myszka (przy testach na PC)
                mp = (e.pos[0] * LW // W, e.pos[1] * LH // H)
                if btn_wlacz.collidepoint(mp):
                    wlacz_wylacz()
                elif btn_losuj.collidepoint(mp):
                    losuj()

        # Przyciski fizyczne: reaguj na moment nacisniecia
        if fiz_wlacz is not None:
            teraz_wl = fiz_wlacz.is_pressed
            if teraz_wl and not poprz_wlacz:
                wlacz_wylacz()
            poprz_wlacz = teraz_wl
        if fiz_losuj is not None:
            teraz_lo = fiz_losuj.is_pressed
            if teraz_lo and not poprz_losuj:
                losuj()
            poprz_losuj = teraz_lo

        # ---------- Logika bebnow ----------
        if stan == SPIN:
            for i in range(3):
                if tryb[i] == 1:
                    pos[i] += SPEED * dt / 1000.0
                    if teraz >= stop_req[i]:
                        idx = STRIP.index(wanted[i])
                        n = int(math.ceil(pos[i])) + 3
                        while n % 6 != idx:
                            n += 1
                        p0[i] = pos[i]
                        cel[i] = n
                        t_dlug[i] = max(1, int((n - p0[i]) * 3.0 / SPEED * 1000))
                        t_start[i] = teraz
                        tryb[i] = 2
                elif tryb[i] == 2:
                    u = min(1.0, (teraz - t_start[i]) / t_dlug[i])
                    pos[i] = p0[i] + (cel[i] - p0[i]) * (1 - (1 - u) ** 3)
                    if u >= 1.0:
                        pos[i] = float(cel[i])
                        tryb[i] = 0
                        wynik[i] = wanted[i]
            if all(t == 0 for t in tryb):
                stan_start = teraz
                if wynik[0] == wynik[1] == wynik[2]:
                    stan = WIN
                else:
                    stan = LOSE
        elif stan == WIN and teraz - stan_start > 3500:
            stan = IDLE

        # ---------- Rysowanie ----------
        migaj = (teraz // 200) % 2 == 0
        wolno = (teraz // 450) % 2 == 0

        if stan == OFF:
            low.blit(tlo_off, (0, 0))
            rysuj_zarowki("off", teraz)
            napis(f_l, "FRUIT SLOTS", (90, 80, 60), (LW // 2, 60), "center")
            if wolno:
                napis(f_m, "NACIŚNIJ PRZYCISK", ZLOTO, (LW // 2, 110), "center", OUT)
                napis(f_m, "ABY WŁĄCZYĆ", ZLOTO, (LW // 2, 130), "center", OUT)
        else:
            low.blit(tlo_win if (stan == WIN and migaj) else tlo, (0, 0))
            tr = "win" if stan == WIN else ("spin" if stan == SPIN else "idle")
            rysuj_zarowki(tr, teraz)

            # Tytul
            if stan == WIN:
                kol_t = (ZLOTO, BIALY, CZERWONY)[(teraz // 120) % 3]
            else:
                kol_t = ZLOTO
            napis(f_l, "FRUIT SLOTS", kol_t, (LW // 2, 28), "center", (150, 20, 30))

            # Panel bebnow
            panel = pygame.Rect(50, 44, 300, 120)
            pygame.draw.rect(low, (30, 10, 20), panel)
            if stan == WIN:
                kol_ramki = ZLOTO if migaj else CZERWONY
            else:
                kol_ramki = ZLOTO
            pygame.draw.rect(low, kol_ramki, panel, 2)

            for i in range(3):
                rysuj_beben(i, kol_ramki if stan == WIN else None)

            # Linia wygrywajaca
            pygame.draw.line(low, (240, 50, 50), (54, PAYLINE_Y), (346, PAYLINE_Y))
            pygame.draw.polygon(low, (240, 50, 50), [(40, PAYLINE_Y - 7), (48, PAYLINE_Y), (40, PAYLINE_Y + 7)])
            pygame.draw.polygon(low, (240, 50, 50), [(360, PAYLINE_Y - 7), (352, PAYLINE_Y), (360, PAYLINE_Y + 7)])

            # Komunikat
            if stan == WIN:
                kol_m = ZLOTO if migaj else BIALY
                napis(f_m, "** WYGRANA! **", kol_m, (LW // 2, msg_y), "center", OUT)
            elif stan == SPIN:
                napis(f_m, "KRĘCI SIĘ...", BIALY, (LW // 2, msg_y), "center", OUT)
            elif stan == LOSE:
                napis(f_m, "SPRÓBUJ JESZCZE!", BIALY, (LW // 2, msg_y), "center", OUT)
            else:
                if wolno:
                    napis(f_m, "NACIŚNIJ LOSUJ", ZLOTO, (LW // 2, msg_y), "center", OUT)

            # Iskry przy wygranej
            if stan == WIN:
                for _ in range(30):
                    kol_i = random.choice([ZLOTO, BIALY, CZERWONY, (120, 220, 255)])
                    pygame.draw.rect(low, kol_i, (random.randrange(LW - 2), random.randrange(LH - 2), 2, 2))

        # Przyciski w stylu arcade (pod spodem podpowiedz klawisza)
        if POKAZ_PRZYCISKI:
            if stan == OFF:
                kol_w = (70, 230, 100) if wolno else (30, 110, 50)
                tekst_w = "WŁĄCZ"
            else:
                kol_w = CZERWONY
                tekst_w = "WYŁĄCZ"
            przycisk(88, 210, kol_w)
            napis(f_m, tekst_w, BIALY, (106, 197), "topleft")
            napis(f_s, "[W]", SZARY, (106, 213), "topleft")

            aktywny = stan in (IDLE, LOSE, WIN)
            if aktywny:
                kol_l = ZLOTO if (migaj or stan == WIN) else (150, 115, 20)
            else:
                kol_l = (90, 70, 20)
            przycisk(248, 210, kol_l)
            napis(f_m, "LOSUJ", BIALY if aktywny else SZARY, (266, 197), "topleft")
            napis(f_s, "[SPACJA]", SZARY, (266, 213), "topleft")

        # Powiekszenie x2 (bez wygladzania = pikselowy styl)
        pygame.transform.scale(low, (W, H), ekran)
        if crt:
            ekran.blit(linie, (0, 0))
        pygame.display.flip()
        dt = zegar.tick(FPS)

    # Pozegnalny ekran przed zamknieciem
    low.blit(tlo_off, (0, 0))
    rysuj_zarowki("off", 0)
    napis(f_m, "DO ZOBACZENIA!", ZLOTO, (LW // 2, LH // 2), "center", OUT)
    pygame.transform.scale(low, (W, H), ekran)
    pygame.display.flip()
    pygame.time.wait(900)

    pygame.quit()
    if WYLACZ_RASPBERRY:
        os.system("sudo shutdown -h now")
    sys.exit()


if __name__ == "__main__":
    main()