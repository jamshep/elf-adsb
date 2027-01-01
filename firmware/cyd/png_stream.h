// Streams a PNG from a URL straight onto the display, one row at a time.
// The CYD has no PSRAM and ~90 KB of free heap with WiFi up, too little for
// online_image's 150 KB frame buffer. This needs only pngle (~43 KB) and a row.
#pragma once
#include <string>
#include <pngle.h>
#include "esp_http_client.h"
#include "esphome/components/display/display.h"
#include "esphome/core/application.h"
#include "esphome/core/log.h"

namespace png_stream {

static const char *const TAG = "png_stream";

struct Ctx {
  esphome::display::Display *disp;
  uint16_t row[320];  // big-endian RGB565, the panel's native format
  uint32_t width;
};

static void on_draw(pngle_t *p, uint32_t x, uint32_t y, uint32_t w, uint32_t h, const uint8_t rgba[4]) {
  auto *c = static_cast<Ctx *>(pngle_get_user_data(p));
  if (x >= 320 || c->width > 320)
    return;
  uint16_t v = ((rgba[0] & 0xF8) << 8) | ((rgba[1] & 0xFC) << 3) | (rgba[2] >> 3);
  c->row[x] = (v >> 8) | (v << 8);
  if (x == c->width - 1)
    c->disp->draw_pixels_at(0, y, c->width, 1, reinterpret_cast<const uint8_t *>(c->row),
                            esphome::display::COLOR_BITNESS_565, true);
}

static void on_init(pngle_t *p, uint32_t w, uint32_t h) {
  static_cast<Ctx *>(pngle_get_user_data(p))->width = w;
  if (w > 320)
    ESP_LOGW(TAG, "image is %ux%u, wider than the panel", (unsigned) w, (unsigned) h);
}

// Returns 200 when it drew a new image, 304 when unchanged (etag matched),
// anything else on failure. etag is updated on success.
static int fetch_and_draw(esphome::display::Display *disp, const std::string &url, std::string &etag) {
  esp_http_client_config_t cfg = {};
  cfg.url = url.c_str();
  cfg.timeout_ms = 10000;
  esp_http_client_handle_t http = esp_http_client_init(&cfg);
  if (http == nullptr)
    return -1;
  if (!etag.empty())
    esp_http_client_set_header(http, "If-None-Match", etag.c_str());
  int status = -1;
  if (esp_http_client_open(http, 0) != ESP_OK) {
    ESP_LOGW(TAG, "can't connect to %s", url.c_str());
  } else {
    esp_http_client_fetch_headers(http);
    status = esp_http_client_get_status_code(http);
    if (status == 200) {
      char *tag = nullptr;
      std::string new_etag;
      if (esp_http_client_get_header(http, "ETag", &tag) == ESP_OK && tag != nullptr)
        new_etag = tag;
      pngle_t *png = pngle_new();
      if (png == nullptr) {
        ESP_LOGE(TAG, "no memory for the PNG decoder");
        status = -2;
      } else {
        static Ctx ctx;  // 640 B row, kept off the loop task's stack
        ctx.disp = disp;
        ctx.width = 0;
        pngle_set_user_data(png, &ctx);
        pngle_set_init_callback(png, on_init);
        pngle_set_draw_callback(png, on_draw);
        uint8_t buf[1024];
        size_t pending = 0;  // pngle may leave bytes unconsumed; keep them for the next feed
        int n;
        while ((n = esp_http_client_read(http, reinterpret_cast<char *>(buf) + pending, sizeof(buf) - pending)) > 0) {
          size_t len = pending + n;
          int used = pngle_feed(png, buf, len);
          if (used < 0) {
            ESP_LOGE(TAG, "PNG decode error: %s", pngle_error(png));
            status = -3;
            break;
          }
          pending = len - used;
          memmove(buf, buf + used, pending);
          esphome::App.feed_wdt();
        }
        if (n < 0)
          status = -4;
        pngle_destroy(png);
        if (status == 200)
          etag = new_etag;
      }
    }
  }
  esp_http_client_close(http);
  esp_http_client_cleanup(http);
  return status;
}

}  // namespace png_stream
