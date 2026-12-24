// Process-local adapter for the RH3 V3.05 WMT launcher only.
// Start only after verifying the detected chip ID and both WLAN modules.
extern int strcmp(const char *, const char *);

int property_get(const char *key, char *value, const char *fallback)
{
    const char *text = fallback ? fallback : "";
    if (!strcmp(key, "vendor.connsys.driver.ready"))
        text = "yes";
    else if (!strcmp(key, "persist.vendor.connsys.chipid"))
        text = "0x6771";
    int i = 0;
    while (i < 91 && text[i]) {
        value[i] = text[i];
        ++i;
    }
    value[i] = 0;
    return i;
}

// There is no Android property store on this system.
int property_set(const char *key, const char *value)
{
    (void)key;
    (void)value;
    return -1;
}
