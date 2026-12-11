// Copy this file to wifi_config.h (same folder) and fill in your WiFi. wifi_config.h is not committed to git.
// Up to three networks; at start the bridge joins the first one that is on the air (bridge 1.3). None found, none
// joined, or no wifi_config.h: it makes its own network "IMU-WIFI-xxxx" with the password AP_PASS; join it from the
// PC and connect to 192.168.4.1. All networks must be 2.4 GHz (a Windows mobile hotspot: Band 2.4 GHz).
#define WIFI_SSID "your-network"
#define WIFI_PASS "your-password"
// #define WIFI_SSID2 "laptop-hotspot"   // e.g. the PC's Windows mobile hotspot
// #define WIFI_PASS2 "hotspot-password"
// #define WIFI_SSID3 ""
// #define WIFI_PASS3 ""
// #define AP_PASS "imu12345"        // own-network password (at least 8 characters)
// #define AP_CHANNEL 6
