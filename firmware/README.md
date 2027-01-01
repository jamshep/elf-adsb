# Firmware

Firmware only knows the renderer URL and its profile name (CLAUDE.md section 4e).

## `crowpanel/`: Elecrow CrowPanel Advance 7.0" (ESP32-S3, 800x480)

ESPHome, built and flashed from the Mac with `uvx esphome` (nothing to install
beyond uv). It fetches `/ticker.png?profile=lcd_7in` from the renderer every
10 s and draws it full screen.

```sh
cd firmware/crowpanel
cp secrets.yaml.example secrets.yaml   # renderer URL, WiFi (2.4 GHz), and OTA and hotspot passwords
uvx esphome run plane-ticker.yaml      # first time over USB, then over WiFi
uvx esphome logs plane-ticker.yaml     # watch it
```

- **USB:** the board's USB-C port goes through a CH340K serial chip
  (`1a86:7522`). macOS has no driver for it: install WCH's
  [CH34XSER_MAC](https://www.wch-ic.com/downloads/CH34XSER_MAC_ZIP.html), allow the
  driver extension in System Settings, then replug. The port shows up as
  `/dev/cu.wchusbserial*`.
- **First build** downloads the ESP-IDF toolchain into `~/.platformio` and takes a
  while. Later builds take a minute or two.
- **Power:** give it a proper 5 V / 2 A supply for normal running.
- **Brightness:** `set_brightness` takes 0 (brightest) to 244 (dimmest); 245
  turns the backlight off.
- **Night dimming:** the panel gets the time over SNTP and dims to `night_brightness`
  (200) from `dim_hour` (20:00) until `wake_hour` (07:00). It's at full brightness
  until the first time sync. Try another schedule without editing the file:
  `uvx esphome -s dim_hour 15 run plane-ticker.yaml`.

## `cyd/`: ESP32-2432S028 "Cheap Yellow Display" (ESP32, 320x240)

A 2.8" ILI9341 board, just for fun. It fetches `/ticker.png?profile=lcd` (the
320x240 row layout) every 10 s.

```sh
cd firmware/cyd
cp ../crowpanel/secrets.yaml.example secrets.yaml   # set ticker_url to ...?profile=lcd
uvx esphome run plane-ticker.yaml
```

- **USB:** use a USB-A to C cable. Over a C-to-C cable the Mac never saw it.
  The CH340 shows up as `/dev/cu.usbserial-*` without WCH's driver.
- **No PSRAM:** with WiFi up there's ~90 KB of heap free, and ESPHome's
  `online_image` needs 150 KB for a 320x240 frame (the biggest free block is
  64 KB). So `png_stream.h` decodes the PNG as it downloads and writes it to the
  panel a row at a time. A new image blocks the main loop for ~0.7 s; an
  unchanged one is a 304.
- **Panel variant:** the USB-C-only board tested has an ILI9341 (model
  `ESP32-2432S028`). If the colors come out wrong, try `ESP32-2432S028-7789` or
  `ESP32-2432S028-9342`.
