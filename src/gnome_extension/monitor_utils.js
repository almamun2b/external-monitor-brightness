var clampPercent = function(value) {
    return Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
};

var monitorId = function(key) {
    return key || '';
};

var makeMonitor = function(key, label) {
    return {
        key,
        label,
        text: 'Syncing…',
        lastPercent: null,
        lastMode: null,
        pendingPercent: null,
        setInFlight: false,
        getInFlight: false,
        generation: 0,
        debounceId: null,
        failures: 0,
        dead: false,
        quick: null,
        panel: null,
    };
};
