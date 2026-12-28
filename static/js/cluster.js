"use strict";
$(document).ready(function () {
    window.i18n = {
        locale: null,
        values: {},

        setTranslations: function (locale, values) {
            this.locale = locale;
            this.values = values || {};
        },

        t: function (key, fallback = '') {
            return this.values[key] ?? fallback ?? key;
        }
    };

    $.ajax({
        url: '/api/language',
        method: 'GET',
        dataType: 'json',
        success: function (response) {
            if (response.status === 1 && response.data) {
                i18n.setTranslations(
                    response.data.code,
                    response.data.values
                );
            }
        },
        error: function () {
            console.error('Failed to load translations');
        }
    });

    const $scene = $('.clusterRgbProfile');
    const $sceneStatus = $('#clusterRgbStatus');
    let confirmedScene = $scene.val();
    let sceneGeneration = 0;
    let sceneWritePending = false;
    let scenePollPending = false;

    function sceneMessage(italian, english) {
        return String(i18n.locale || '').toLowerCase().startsWith('it') ? italian : english;
    }

    $scene.on('change', function () {
        const deviceId = $("#deviceId").val();
        const requested = $(this).val();
        const profile = String(requested || '').split(";");
        // The selector always represents the last confirmed scene, not an
        // optimistic command. A new selection cannot queue a second write.
        $scene.val(confirmedScene);
        if (sceneWritePending || requested === confirmedScene) return;
        if (profile.length !== 2 || profile[0] !== '0' || !profile[1]) {
            toast.warning(i18n.t('txtInvalidProfileSelected'));
            return false;
        }
        sceneWritePending = true;
        sceneGeneration++;
        $scene.prop('disabled', true);
        $sceneStatus.text(sceneMessage('Aggiornamento scena', 'Updating scene'));
        const pf = { deviceId: deviceId, channelId: 0, profile: profile[1] };

        $.ajax({
            url: '/api/color',
            type: 'POST',
            data: JSON.stringify(pf, null, 2),
            cache: false,
            timeout: 10000,
            success: function(response) {
                if (response?.status === 1) {
                    // Preserve the existing authoritative reload after acceptance.
                    location.reload();
                } else {
                    $sceneStatus.text(sceneMessage('Scena non confermata', 'Scene not confirmed'));
                    toast.warning(response?.message || sceneMessage('Modifica non accettata', 'Change not accepted'));
                }
            },
            error: function() {
                $sceneStatus.text(sceneMessage('Scena non confermata', 'Scene not confirmed'));
                toast.warning(sceneMessage('Impossibile confermare la modifica', 'Unable to confirm change'));
            },
            complete: function() {
                sceneWritePending = false;
                $scene.prop('disabled', false);
            }
        });
    });

    function syncClusterProfile() {
        const deviceId = $("#deviceId").val();
        if (!deviceId || sceneWritePending || scenePollPending) return;
        const generation = sceneGeneration;
        scenePollPending = true;

        $.ajax({
            url: '/api/devices/' + deviceId,
            type: 'GET',
            cache: false,
            timeout: 5000,
            success: function (response) {
                // In-flight reads from before a command cannot replace the
                // previous confirmation or show an unaccepted scene.
                if (generation !== sceneGeneration || sceneWritePending) return;
                const profile = response?.device?.DeviceProfile?.RGBProfile;
                if (typeof profile !== 'string' || profile.length === 0) {
                    $sceneStatus.text(sceneMessage('Stato scena non disponibile', 'Scene status unavailable'));
                    return;
                }
                const value = '0;' + profile;
                if ($scene.find('option').filter(function () { return this.value === value; }).length > 0) {
                    confirmedScene = value;
                    if ($scene.val() !== value) $scene.val(value);
                } else {
                    confirmedScene = '';
                    $scene.val('');
                }
                $('#table tbody tr td:nth-child(3)').text(profile);
                $sceneStatus.text('');
            },
            error: function () {
                if (generation === sceneGeneration && !sceneWritePending)
                    $sceneStatus.text(sceneMessage('Stato scena non disponibile', 'Scene status unavailable'));
            },
            complete: function () {
                scenePollPending = false;
            }
        });
    }

    setInterval(syncClusterProfile, 1000);

    $('#brightnessSlider').on('change', function () {
        const deviceId = $("#deviceId").val();
        const brightness = $(this).val();
        const brightnessValue = parseInt(brightness);

        if (brightnessValue < 0 || brightnessValue > 100) {
            toast.warning(i18n.t('txtInvalidBrightness'));
            return false;
        }

        const pf = {};
        pf["deviceId"] = deviceId;
        pf["brightness"] = brightnessValue;

        const json = JSON.stringify(pf, null, 2);

        $.ajax({
            url: '/api/brightness/gradual',
            type: 'POST',
            data: json,
            cache: false,
            success: function(response) {
                try {
                    if (response.status === 1) {
                        toast.success(response.message);
                    } else {
                        toast.warning(response.message);
                    }
                } catch (err) {
                    toast.warning(response.message);
                }
            }
        });
    });

    const $brightnessSlider = $("#brightnessSlider");
    const $brightnessSliderValue = $("#brightnessSliderValue");
    function updateSlider() {
        const min = Number($brightnessSlider.attr("min"));
        const max = Number($brightnessSlider.attr("max"));
        const value = Number($brightnessSlider.val());

        const percent = ((value - min) / (max - min)) * 100;

        $brightnessSlider.css("--slider-progress", percent + "%");
        $brightnessSliderValue.text(value + " %");
    }

    if ($brightnessSlider.length) {
        $brightnessSlider.on("input", updateSlider);
        updateSlider();
    }
});
