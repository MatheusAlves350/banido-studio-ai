// =========================================================================
// VALIDAÇÃO DE LEGIBILIDADE DE LEGENDAS (espelho de app/transcription/subtitle_checks.py)
// =========================================================================

const SUBTITLE_CHECK_LIMITS = {
    maxCps: 20.0,
    maxLineChars: 42,
    maxTotalChars: 84,
    minDurationSec: 0.8,
    maxDurationSec: 7.0,
    overlapEpsilonSec: 1e-6,
};

const SUBTITLE_ISSUE_CATEGORIES = [
    "cps_high",
    "line_too_long",
    "too_short",
    "too_long",
    "time_overlap",
];

const SUBTITLE_ISSUE_LABELS = {
    cps_high: "Leitura rápida",
    line_too_long: "Linha longa",
    too_short: "Duração curta",
    too_long: "Duração longa",
    time_overlap: "Tempo sobreposto",
};

function _safeSubtitleFloat(value, fallback = 0) {
    const num = Number(value);
    return Number.isFinite(num) ? num : fallback;
}

function formatTranscriptSrtLabel(seg) {
    const raw = seg && seg.speaker !== undefined && seg.speaker !== null && seg.speaker !== ""
        ? String(seg.speaker)
        : "Amigo";
    const norm = raw.trim().toLowerCase();
    const isMulti = Boolean(seg && seg.multi_speaker) || norm === "vários" || norm === "varios";
    if (isMulti) return "Vários";
    if (seg && seg.overlap) return `${raw} | sobreposta`;
    return raw;
}

function formatTranscriptSrtText(seg) {
    const label = formatTranscriptSrtLabel(seg);
    const text = String((seg && seg.text) || "").trim();
    return `[${label}]: ${text}`;
}

function evaluateTranscriptSegmentIssues(seg, nextSeg = null) {
    const safeSeg = seg || {};
    const start = _safeSubtitleFloat(safeSeg.start, 0);
    const end = _safeSubtitleFloat(safeSeg.end, start);
    const duration = Math.max(0, end - start);

    const displayText = formatTranscriptSrtText(safeSeg);
    const lines = displayText.split(/\r?\n/);
    let maxLineChars = 0;
    for (let i = 0; i < lines.length; i++) {
        if (lines[i].length > maxLineChars) {
            maxLineChars = lines[i].length;
        }
    }
    const totalChars = displayText.replace(/\r?\n/g, "").length;
    const cps = duration > 0 ? totalChars / duration : null;

    const issues = [];
    if ((cps !== null && cps > SUBTITLE_CHECK_LIMITS.maxCps) || (duration <= 0 && totalChars > 0)) {
        issues.push("cps_high");
    }
    if (maxLineChars > SUBTITLE_CHECK_LIMITS.maxLineChars || totalChars > SUBTITLE_CHECK_LIMITS.maxTotalChars) {
        issues.push("line_too_long");
    }
    if (duration < SUBTITLE_CHECK_LIMITS.minDurationSec) {
        issues.push("too_short");
    } else if (duration > SUBTITLE_CHECK_LIMITS.maxDurationSec) {
        issues.push("too_long");
    }
    if (nextSeg && typeof nextSeg === "object") {
        const nextStart = _safeSubtitleFloat(nextSeg.start, end);
        if (end > nextStart + SUBTITLE_CHECK_LIMITS.overlapEpsilonSec) {
            issues.push("time_overlap");
        }
    }

    return {
        issues,
        duration: Math.round(duration * 1000) / 1000,
        chars: totalChars,
        maxLineChars,
        cps: cps !== null ? Math.round(cps * 10) / 10 : null,
        displayText,
    };
}

function analyzeTranscriptIssues(segments) {
    const list = Array.isArray(segments) ? segments : [];
    const counts = {
        cps_high: 0,
        line_too_long: 0,
        too_short: 0,
        too_long: 0,
        time_overlap: 0,
    };
    const issuesByIndex = {};
    let totalIssues = 0;

    for (let idx = 0; idx < list.length; idx++) {
        const nextSeg = idx + 1 < list.length ? list[idx + 1] : null;
        const result = evaluateTranscriptSegmentIssues(list[idx], nextSeg);
        if (result.issues.length > 0) {
            issuesByIndex[String(idx)] = result.issues;
            for (let j = 0; j < result.issues.length; j++) {
                const code = result.issues[j];
                counts[code] = (counts[code] || 0) + 1;
                totalIssues++;
            }
        }
    }

    return {
        total_segments: list.length,
        total_segments_with_issues: Object.keys(issuesByIndex).length,
        total_issues: totalIssues,
        counts,
        issues_by_index: issuesByIndex,
    };
}

function _formatDecimalPtBr(num, decimals = 1) {
    return Number(num).toFixed(decimals).replace(".", ",");
}

function formatTranscriptIssueBadgeText(code, metrics) {
    const m = metrics || {};
    if (code === "cps_high") {
        if (typeof m.cps === "number" && Number.isFinite(m.cps)) {
            return `Leitura rápida ${Math.round(m.cps)} car/s`;
        }
        return "Leitura rápida";
    }
    if (code === "line_too_long") {
        const chars = Number(m.maxLineChars || m.chars || 0);
        return chars > 0 ? `Linha longa ${chars} car` : "Linha longa";
    }
    if (code === "too_short") {
        return `Duração curta ${_formatDecimalPtBr(m.duration || 0, 1)} s`;
    }
    if (code === "too_long") {
        return `Duração longa ${_formatDecimalPtBr(m.duration || 0, 1)} s`;
    }
    if (code === "time_overlap") {
        return "Tempo sobreposto";
    }
    return SUBTITLE_ISSUE_LABELS[code] || String(code || "");
}

function formatTranscriptIssueTooltip(code, metrics) {
    const m = metrics || {};
    if (code === "cps_high") {
        const cpsText = typeof m.cps === "number" && Number.isFinite(m.cps)
            ? `${_formatDecimalPtBr(m.cps, 1)} car/s`
            : "duração zerada";
        return `Velocidade de leitura de ${cpsText} (recomendado: até 20 car/s no texto do .srt).`;
    }
    if (code === "line_too_long") {
        const chars = Number(m.maxLineChars || m.chars || 0);
        return `Linha formatada no .srt com ${chars} caracteres (recomendado: até 42 por linha e 84 no total).`;
    }
    if (code === "too_short") {
        return `Fala com ${_formatDecimalPtBr(m.duration || 0, 2)} s de duração (recomendado: pelo menos 0,8 s).`;
    }
    if (code === "too_long") {
        return `Fala com ${_formatDecimalPtBr(m.duration || 0, 1)} s de duração (recomendado: até 7,0 s).`;
    }
    if (code === "time_overlap") {
        return "O horário de fim desta fala ultrapassa o início da fala seguinte no arquivo .srt.";
    }
    return "";
}
