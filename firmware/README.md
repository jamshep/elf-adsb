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
