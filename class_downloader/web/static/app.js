(() => {
    const state = {
        env: null,
        settings: {
            auto_clean_cache: false,
            default_video_quality: "balanced",
            default_audio_bitrate: "128k",
        },
        storage: null,
        analysis: null,
        outputDir: null,
        pollTimer: null,
    };

    const $ = (id) => document.getElementById(id);

    // Theme management
    function applyTheme(theme) {
        document.documentElement.setAttribute("data-theme", theme);
        $("themeToggleBtn").textContent = theme === "dark" ? "☀️" : "🌙";
        try {
            localStorage.setItem("amirreza_theme", theme);
        } catch (_) {}
    }

    function initTheme() {
        let saved = "dark";
        try {
            saved = localStorage.getItem("amirreza_theme") || "dark";
        } catch (_) {}
        applyTheme(saved);
    }

    $("themeToggleBtn").addEventListener("click", () => {
        const current = document.documentElement.getAttribute("data-theme") || "dark";
        applyTheme(current === "dark" ? "light" : "dark");
    });

    // Formatting helpers
    function formatBytes(bytes) {
        if (!bytes || bytes <= 0) return "0 B";
        const units = ["B", "KB", "MB", "GB"];
        let idx = 0;
        let val = bytes;
        while (val >= 1024 && idx < units.length - 1) {
            val /= 1024;
            idx++;
        }
        return `${val.toFixed(val >= 100 || idx === 0 ? 0 : 1)} ${units[idx]}`;
    }

    function formatDuration(sec) {
        if (!sec || sec <= 0) return "نامشخص";
        const s = Math.round(sec);
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const r = s % 60;
        if (h > 0) return `${h} ساعت و ${m} دقیقه`;
        if (m > 0) return `${m} دقیقه و ${r} ثانیه`;
        return `${r} ثانیه`;
    }

    function formatAge(sec) {
        if (sec < 60) return "لحظاتی پیش";
        if (sec < 3600) return `${Math.floor(sec / 60)} دقیقه پیش`;
        if (sec < 86400) return `${Math.floor(sec / 3600)} ساعت پیش`;
        return `${Math.floor(sec / 86400)} روز پیش`;
    }

    function escapeHtml(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function setStep(stepNum) {
        ["step1", "step2", "step3"].forEach((id, i) => {
            $(id).classList.toggle("hidden", i + 1 !== stepNum);
            const nav = $(`stepNav${i + 1}`);
            nav.classList.remove("active", "done");
            if (i + 1 === stepNum) nav.classList.add("active");
            if (i + 1 < stepNum) nav.classList.add("done");
        });
        window.scrollTo({ top: 0, behavior: "smooth" });
    }

    async function apiGet(url) {
        let res;
        try {
            res = await fetch(url, { cache: "no-store" });
        } catch (err) {
            throw new Error("اتصال به سرور محلی برنامه برقرار نشد. مطمئن شوید برنامه در حال اجراست (پنجره ترمینال بسته نشده باشد) و دوباره تلاش کنید.");
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "خطا در ارتباط با سرور محلی");
        return data;
    }

    async function apiPost(url, body) {
        let res;
        try {
            res = await fetch(url, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
        } catch (err) {
            throw new Error("اتصال به سرور محلی برنامه برقرار نشد. مطمئن شوید برنامه در حال اجراست (پنجره ترمینال بسته نشده باشد) و دوباره تلاش کنید.");
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "خطا در ارسال درخواست");
        return data;
    }

    // Environment & Settings
    async function loadEnvStatus() {
        try {
            const env = await apiGet("/api/status");
            state.env = env;
            if (env.settings) {
                state.settings = env.settings;
                syncSettingsToUI();
            }
            const badges = [];
            if (env.ffmpeg_available) {
                badges.push('<span class="badge badge-ok">✓ FFmpeg فعال</span>');
            } else {
                badges.push('<span class="badge badge-warn">⚠ FFmpeg یافت نشد</span>');
            }
            $("envBadges").innerHTML = badges.join("");
        } catch (err) {
            $("envBadges").innerHTML = '<span class="badge badge-warn">خطا در وضعیت</span>';
        }
    }

    function syncSettingsToUI() {
        $("autoCleanCacheCheck").checked = Boolean(state.settings.auto_clean_cache);
        $("modalAutoCleanCheck").checked = Boolean(state.settings.auto_clean_cache);
        $("videoQualitySelect").value = state.settings.default_video_quality || "balanced";
        $("audioBitrateSelect").value = state.settings.default_audio_bitrate || "128k";
    }

    async function persistSetting(partial) {
        try {
            state.settings = await apiPost("/api/settings", partial);
            syncSettingsToUI();
        } catch (_) {}
    }

    $("autoCleanCacheCheck").addEventListener("change", (e) => {
        persistSetting({ auto_clean_cache: e.target.checked });
    });
    $("modalAutoCleanCheck").addEventListener("change", (e) => {
        persistSetting({ auto_clean_cache: e.target.checked });
    });
    $("videoQualitySelect").addEventListener("change", (e) => {
        persistSetting({ default_video_quality: e.target.value });
    });
    $("audioBitrateSelect").addEventListener("change", (e) => {
        persistSetting({ default_audio_bitrate: e.target.value });
    });

    // Storage Manager
    async function refreshStorage() {
        try {
            const data = await apiGet("/api/storage");
            state.storage = data;
            $("headerStorageSize").textContent = formatBytes(data.total_bytes);
            renderStorageModal(data);
        } catch (_) {
            $("headerStorageSize").textContent = "—";
        }
    }

    function renderStorageModal(data) {
        $("statOutputSize").textContent = formatBytes(data.output_bytes);
        $("statCacheSize").textContent = formatBytes(data.cache_bytes);
        $("statTotalSize").textContent = formatBytes(data.total_bytes);
        $("outputsCountBadge").textContent = String(data.output_count || 0);
        $("cacheCountBadge").textContent = String(data.cache_count || 0);

        const total = Math.max(1, data.total_bytes || 0);
        const outPct = data.total_bytes > 0 ? (data.output_bytes / total) * 100 : 0;
        const cachePct = data.total_bytes > 0 ? (data.cache_bytes / total) * 100 : 0;
        $("storageBarOutput").style.width = `${outPct.toFixed(1)}%`;
        $("storageBarCache").style.width = `${cachePct.toFixed(1)}%`;

        // Outputs bucket
        const outList = $("storageOutputsList");
        outList.innerHTML = "";
        if (!data.output_items || data.output_items.length === 0) {
            outList.innerHTML = '<div class="empty-note">هنوز هیچ خروجی ذخیره‌شده‌ای وجود ندارد.</div>';
        } else {
            data.output_items.forEach((item) => {
                const el = document.createElement("div");
                el.className = "storage-item";
                const chipsHtml = (item.files || []).slice(0, 6).map((f) => `
                    <a class="file-chip" href="/api/download?file=${encodeURIComponent(f.path)}">
                        <span>${escapeHtml(f.name)}</span>
                        <span class="muted-text">(${formatBytes(f.size)})</span>
                    </a>
                `).join("");
                el.innerHTML = `
                    <div class="storage-item-top">
                        <div>
                            <div class="storage-item-name" dir="ltr">${escapeHtml(item.name)}</div>
                            <div class="storage-item-meta">${formatBytes(item.size)} • ${item.file_count} فایل • ${formatAge(item.age_seconds)}</div>
                        </div>
                        <div class="storage-item-actions">
                            <button class="btn btn-ghost btn-sm open-dir-btn" type="button">📂 پوشه</button>
                            <button class="btn btn-danger-soft btn-sm del-item-btn" type="button">حذف</button>
                        </div>
                    </div>
                    ${chipsHtml ? `<div class="storage-files-chips">${chipsHtml}</div>` : ""}
                `;
                el.querySelector(".open-dir-btn").addEventListener("click", () => {
                    apiPost("/api/open-folder", { path: item.path }).catch((e) => alert(e.message));
                });
                el.querySelector(".del-item-btn").addEventListener("click", async () => {
                    if (!confirm(`پوشه خروجی «${item.name}» برای همیشه حذف شود؟`)) return;
                    const res = await apiPost("/api/storage/delete", { kind: "output", id: item.id });
                    state.storage = res.storage;
                    $("headerStorageSize").textContent = formatBytes(res.storage.total_bytes);
                    renderStorageModal(res.storage);
                });
                outList.appendChild(el);
            });
        }

        // Cache bucket
        const cacheList = $("storageCacheList");
        cacheList.innerHTML = "";
        if (!data.cache_items || data.cache_items.length === 0) {
            cacheList.innerHTML = '<div class="empty-note">حافظه کش موقت کاملاً خالی و تمیز است. ✨</div>';
        } else {
            data.cache_items.forEach((item) => {
                const el = document.createElement("div");
                el.className = "storage-item";
                el.innerHTML = `
                    <div class="storage-item-top">
                        <div>
                            <div class="storage-item-name" dir="ltr">${escapeHtml(item.name)}</div>
                            <div class="storage-item-meta">${formatBytes(item.size)} • ${item.file_count} فایل موقت • ${formatAge(item.age_seconds)}</div>
                        </div>
                        <div class="storage-item-actions">
                            <button class="btn btn-danger-soft btn-sm del-item-btn" type="button">پاک کردن</button>
                        </div>
                    </div>
                `;
                el.querySelector(".del-item-btn").addEventListener("click", async () => {
                    const res = await apiPost("/api/storage/delete", { kind: "cache", id: item.id });
                    state.storage = res.storage;
                    $("headerStorageSize").textContent = formatBytes(res.storage.total_bytes);
                    renderStorageModal(res.storage);
                });
                cacheList.appendChild(el);
            });
        }
    }

    $("openStorageBtn").addEventListener("click", () => {
        $("storageModal").classList.remove("hidden");
        refreshStorage();
    });
    $("closeStorageBtn").addEventListener("click", () => {
        $("storageModal").classList.add("hidden");
    });
    $("storageModal").addEventListener("click", (e) => {
        if (e.target === $("storageModal")) $("storageModal").classList.add("hidden");
    });

    document.querySelectorAll("[data-storage-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.querySelectorAll("[data-storage-tab]").forEach((b) => b.classList.remove("active"));
            document.querySelectorAll(".storage-panel").forEach((p) => p.classList.remove("active"));
            btn.classList.add("active");
            $(btn.dataset.storageTab).classList.add("active");
        });
    });

    $("openOutputsRootBtn").addEventListener("click", () => {
        if (state.storage) apiPost("/api/open-folder", { path: state.storage.output_dir }).catch((e) => alert(e.message));
    });
    $("openCacheRootBtn").addEventListener("click", () => {
        if (state.storage) apiPost("/api/open-folder", { path: state.storage.cache_dir }).catch((e) => alert(e.message));
    });
    $("clearCacheBtn").addEventListener("click", async () => {
        if (!confirm("همه فایل‌های کش موقت پاک شوند؟ (فایل‌های خروجی نهایی شما دست نمی‌خورند)")) return;
        const res = await apiPost("/api/storage/clear", { kind: "cache" });
        state.storage = res.storage;
        $("headerStorageSize").textContent = formatBytes(res.storage.total_bytes);
        renderStorageModal(res.storage);
    });
    $("clearOutputsBtn").addEventListener("click", async () => {
        if (!confirm("هشدار: همه پوشه‌های خروجی ساخته‌شده حذف شوند؟")) return;
        const res = await apiPost("/api/storage/clear", { kind: "output" });
        state.storage = res.storage;
        $("headerStorageSize").textContent = formatBytes(res.storage.total_bytes);
        renderStorageModal(res.storage);
    });

    // Render recent ZIPs from ~/Downloads
    async function renderRecentZips(containerId) {
        const box = $(containerId);
        box.innerHTML = '<p class="muted-text">در حال بررسی...</p>';
        try {
            const data = await apiGet("/api/recent-zips");
            const zips = data.zips || [];
            if (zips.length === 0) {
                box.innerHTML = '<p class="muted-text">هیچ فایل ZIP اخیری در پوشه Downloads پیدا نشد.</p>';
                return;
            }
            box.innerHTML = "";
            zips.forEach((z) => {
                const row = document.createElement("div");
                row.className = "recent-item";
                row.innerHTML = `
                    <div class="recent-item-info">
                        <div class="recent-item-name" dir="ltr">${escapeHtml(z.name)}</div>
                        <div class="recent-item-meta">${formatBytes(z.size)} • ${formatAge(z.age_seconds)}</div>
                    </div>
                    <button class="btn btn-secondary btn-sm" type="button">انتخاب و تحلیل</button>
                `;
                row.querySelector("button").addEventListener("click", () => importLocalZip(z.path));
                box.appendChild(row);
            });
        } catch (err) {
            box.innerHTML = `<p class="muted-text">خطا در خواندن پوشه Downloads: ${escapeHtml(err.message)}</p>`;
        }
    }

    // Step 1 Tabs
    document.querySelectorAll("[data-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.querySelectorAll("[data-tab]").forEach((b) => b.classList.remove("active"));
            document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
            btn.classList.add("active");
            $(btn.dataset.tab).classList.add("active");
            if (btn.dataset.tab === "fileTab") {
                renderRecentZips("recentZipsList");
            }
        });
    });

    // Polling helper
    function pollJob(jobId, { onUpdate, onDone, onAuthRequired, onError }) {
        if (state.pollTimer) clearInterval(state.pollTimer);
        const tick = async () => {
            try {
                const job = await apiGet(`/api/jobs/${jobId}`);
                onUpdate(job);
                if (job.status === "done") {
                    clearInterval(state.pollTimer);
                    state.pollTimer = null;
                    refreshStorage();
                    onDone(job.result);
                } else if (job.status === "auth_required") {
                    clearInterval(state.pollTimer);
                    state.pollTimer = null;
                    if (onAuthRequired) onAuthRequired(job);
                } else if (job.status === "error") {
                    clearInterval(state.pollTimer);
                    state.pollTimer = null;
                    onError(job.error || job.message || "خطای نامشخص");
                }
            } catch (err) {
                clearInterval(state.pollTimer);
                state.pollTimer = null;
                onError(err.message);
            }
        };
        tick();
        state.pollTimer = setInterval(tick, 500);
    }

    function resetStep1Alerts() {
        $("step1Error").classList.add("hidden");
        $("authBox").classList.add("hidden");
        $("authRecentWrapper").classList.add("hidden");
    }

    function showStep1Progress(show, pct = 0, msg = "", meta = "") {
        $("step1Progress").classList.toggle("hidden", !show);
        $("step1ProgressPct").textContent = `${Math.round(pct)}%`;
        $("step1ProgressFill").style.width = `${Math.max(0, Math.min(100, pct))}%`;
        $("step1ProgressMsg").textContent = msg;
        $("step1ProgressMeta").textContent = meta;
    }

    // Step 1A: Fetch URL
    async function handleFetchUrl() {
        resetStep1Alerts();
        const url = $("urlInput").value.trim();
        const name = $("nameInput").value.trim();
        const cookie = $("cookieInput").value.trim();
        const allow_insecure_ssl = $("insecureSslCheck").checked;

        if (!url) {
            $("step1Error").textContent = "لطفاً آدرس جلسه را وارد کنید.";
            $("step1Error").classList.remove("hidden");
            return;
        }

        $("fetchBtn").disabled = true;
        showStep1Progress(true, 5, "در حال اتصال به سرور...");

        try {
            const resp = await apiPost("/api/fetch-url", { url, name, cookie, allow_insecure_ssl });
            pollJob(resp.job_id, {
                onUpdate: (job) => {
                    let meta = "";
                    if (job.downloaded_bytes > 0) {
                        meta = job.total_bytes > 0
                            ? `${formatBytes(job.downloaded_bytes)} از ${formatBytes(job.total_bytes)}`
                            : `دانلودشده: ${formatBytes(job.downloaded_bytes)}`;
                    }
                    showStep1Progress(true, job.progress, job.message, meta);
                },
                onDone: (analysis) => {
                    $("fetchBtn").disabled = false;
                    showStep1Progress(false);
                    openStep2(analysis);
                },
                onAuthRequired: (job) => {
                    $("fetchBtn").disabled = false;
                    showStep1Progress(false);
                    $("authReasonText").textContent = job.message;
                    $("browserDownloadBtn").href = (job.extra && job.extra.zip_url) || resp.zip_url;
                    $("authBox").classList.remove("hidden");
                },
                onError: (errMsg) => {
                    $("fetchBtn").disabled = false;
                    showStep1Progress(false);
                    $("step1Error").textContent = errMsg;
                    $("step1Error").classList.remove("hidden");
                },
            });
        } catch (err) {
            $("fetchBtn").disabled = false;
            showStep1Progress(false);
            $("step1Error").textContent = err.message;
            $("step1Error").classList.remove("hidden");
        }
    }

    // Step 1B: Import local ZIP
    async function importLocalZip(filePath) {
        resetStep1Alerts();
        showStep1Progress(true, 15, "در حال بارگذاری فایل ZIP...");
        try {
            const name = $("nameInput").value.trim();
            const resp = await apiPost("/api/import-local", { path: filePath, name });
            pollJob(resp.job_id, {
                onUpdate: (job) => showStep1Progress(true, job.progress, job.message),
                onDone: (analysis) => {
                    showStep1Progress(false);
                    openStep2(analysis);
                },
                onError: (errMsg) => {
                    showStep1Progress(false);
                    $("step1Error").textContent = errMsg;
                    $("step1Error").classList.remove("hidden");
                },
            });
        } catch (err) {
            showStep1Progress(false);
            $("step1Error").textContent = err.message;
            $("step1Error").classList.remove("hidden");
        }
    }

    // Step 1C: Upload ZIP
    async function uploadZipFile(file) {
        if (!file || !file.name.toLowerCase().endsWith(".zip")) {
            $("step1Error").textContent = "لطفاً یک فایل با پسوند .zip انتخاب کنید.";
            $("step1Error").classList.remove("hidden");
            return;
        }
        resetStep1Alerts();
        showStep1Progress(true, 15, `در حال ارسال ${file.name}...`);
        try {
            const res = await fetch("/api/upload-zip", {
                method: "POST",
                headers: {
                    "Content-Type": "application/octet-stream",
                    "X-Filename": encodeURIComponent(file.name),
                },
                body: file,
            });
            const resp = await res.json();
            if (!res.ok) throw new Error(resp.error || "خطا در آپلود فایل");

            pollJob(resp.job_id, {
                onUpdate: (job) => showStep1Progress(true, job.progress, job.message),
                onDone: (analysis) => {
                    showStep1Progress(false);
                    openStep2(analysis);
                },
                onError: (errMsg) => {
                    showStep1Progress(false);
                    $("step1Error").textContent = errMsg;
                    $("step1Error").classList.remove("hidden");
                },
            });
        } catch (err) {
            showStep1Progress(false);
            $("step1Error").textContent = err.message;
            $("step1Error").classList.remove("hidden");
        }
    }

    // Step 2: Dynamic Options
    function createOptionCard({ id, name, title, desc, badge, checked, disabled, dataAttrs = {} }) {
        const label = document.createElement("label");
        label.className = `option-card${checked ? " selected" : ""}${disabled ? " disabled" : ""}`;
        const input = document.createElement("input");
        input.type = "checkbox";
        input.id = id;
        input.name = name || id;
        input.checked = Boolean(checked) && !disabled;
        input.disabled = Boolean(disabled);
        Object.entries(dataAttrs).forEach(([k, v]) => {
            input.dataset[k] = v;
        });

        input.addEventListener("change", () => {
            label.classList.toggle("selected", input.checked);
        });

        const body = document.createElement("div");
        body.className = "option-body";
        body.innerHTML = `
            <div class="option-title-row">
                <span class="option-title">${escapeHtml(title)}</span>
                ${badge ? `<span class="badge badge-type">${escapeHtml(badge)}</span>` : ""}
            </div>
            ${desc ? `<div class="option-desc">${escapeHtml(desc)}</div>` : ""}
        `;

        label.appendChild(input);
        label.appendChild(body);
        return label;
    }

    function openStep2(analysis) {
        state.analysis = analysis;
        const caps = analysis.capabilities;
        const ffmpegOk = analysis.ffmpeg_available;

        $("analysisTitle").textContent = `محتوای کشف‌شده در «${analysis.session_name}»`;
        $("analysisSubtitle").textContent = "گزینه‌های زیر دقیقاً متناسب با فایل‌های واقعی همین جلسه ساخته شده‌اند:";
        $("outputNameInput").value = analysis.session_name;
        $("ffmpegWarning").classList.toggle("hidden", ffmpegOk);
        $("step2Error").classList.add("hidden");
        $("step2Progress").classList.add("hidden");

        const summaryItems = [
            { label: "مدت تخمینی جلسه", value: formatDuration(analysis.total_duration) },
            { label: "حجم فایل کلاس", value: formatBytes(analysis.zip_size) },
            { label: "جریان‌های صوتی", value: `${analysis.streams.audio.length} بخش` },
            { label: "اسکرین‌شیر / ویدیو", value: `${analysis.streams.screenshare.length + analysis.streams.webcam.length} بخش` },
            { label: "فایل / جزوه", value: `${analysis.documents.length} فایل` },
        ];
        $("summaryGrid").innerHTML = summaryItems.map((it) => `
            <div class="summary-tile">
                <div class="summary-tile-label">${escapeHtml(it.label)}</div>
                <div class="summary-tile-value">${escapeHtml(it.value)}</div>
            </div>
        `).join("");

        const mediaList = $("mediaOptionsList");
        mediaList.innerHTML = "";
        let hasAnyMedia = false;

        if (caps.has_voice) {
            hasAnyMedia = true;
            mediaList.appendChild(createOptionCard({
                id: "opt_voice_mp3",
                title: "ویس کلاس (فقط صدا)",
                badge: "MP3",
                desc: `ترکیب دقیق و بدون تداخل ${analysis.streams.audio.length} جریان صوتی کلاس بر اساس زمان‌بندی واقعی`,
                checked: ffmpegOk,
                disabled: !ffmpegOk,
            }));
        }

        if (caps.has_video) {
            hasAnyMedia = true;
            const videoSourceText = caps.has_screenshare
                ? "ترکیب تصویر اسکرین‌شیر با صدای سینک‌شده کلاس"
                : "ترکیب تصویر وبکم با صدای سینک‌شده کلاس";
            mediaList.appendChild(createOptionCard({
                id: "opt_class_video_mp4",
                title: "ویدیوی کامل کلاس (تصویر + صدا)",
                badge: "MP4",
                desc: videoSourceText,
                checked: ffmpegOk,
                disabled: !ffmpegOk,
            }));
        }

        if (caps.has_screenshare) {
            mediaList.appendChild(createOptionCard({
                id: "opt_screenshare_only_mp4",
                title: "فقط ویدیوی اسکرین‌شیر (بدون صدا)",
                badge: "MP4",
                desc: `خروجی تصویری خالص از ${analysis.streams.screenshare.length} بخش اشتراک‌گذاری صفحه`,
                checked: false,
                disabled: !ffmpegOk,
            }));
        }

        if (caps.has_webcam) {
            mediaList.appendChild(createOptionCard({
                id: "opt_webcam_mp4",
                title: "ویدیوی وبکم استاد/کلاس",
                badge: "MP4",
                desc: `در این کلاس ${analysis.streams.webcam.length} جریان وبکم تشخیص داده شد`,
                checked: false,
                disabled: !ffmpegOk,
            }));
        }

        if (!hasAnyMedia) {
            mediaList.innerHTML = '<div class="empty-note">در این فایل هیچ جریان صوتی یا ویدیویی پیدا نشد.</div>';
        }

        const docsList = $("docsOptionsList");
        docsList.innerHTML = "";
        const toggleDocsBtn = $("toggleAllDocsBtn");

        if (analysis.documents.length > 0) {
            toggleDocsBtn.classList.remove("hidden");
            analysis.documents.forEach((doc) => {
                docsList.appendChild(createOptionCard({
                    id: `opt_${doc.id}`,
                    name: "doc_option",
                    title: doc.name,
                    badge: doc.extension,
                    desc: `${doc.category_label} • حجم: ${formatBytes(doc.size)}${doc.source && doc.source !== "اصلی" ? ` • داخل ${doc.source}` : ""}`,
                    checked: true,
                    disabled: false,
                    dataAttrs: { docId: doc.id },
                }));
            });
            updateToggleDocsLabel();
        } else {
            toggleDocsBtn.classList.add("hidden");
            docsList.innerHTML = '<div class="empty-note">در این جلسه هیچ فایل PDF، پاورپوینت یا جزوه‌ای آپلود نشده است.</div>';
        }

        const extrasList = $("extrasOptionsList");
        extrasList.innerHTML = "";

        if (caps.has_chat) {
            extrasList.appendChild(createOptionCard({
                id: "opt_chat_txt",
                title: `متن چت‌های کلاس (${analysis.chat_count} پیام)`,
                badge: "TXT",
                desc: "ذخیره تمام پیام‌های چت کلاس به همراه زمان ارسال در یک فایل متنی مرتب",
                checked: true,
                disabled: false,
            }));
        }

        extrasList.appendChild(createOptionCard({
            id: "opt_raw_zip",
            title: "نگه‌داشتن فایل ZIP خام کامل جلسه",
            badge: "ZIP",
            desc: "کپی کردن فایل ZIP اصلی در کنار خروجی‌ها برای بایگانی",
            checked: false,
            disabled: false,
        }));

        buildPresets(analysis);
        setStep(2);
    }

    function setCheckbox(id, val) {
        const el = $(id);
        if (!el || el.disabled) return;
        el.checked = Boolean(val);
        el.closest(".option-card").classList.toggle("selected", el.checked);
    }

    function setAllDocs(val) {
        document.querySelectorAll('input[name="doc_option"]').forEach((el) => {
            el.checked = Boolean(val);
            el.closest(".option-card").classList.toggle("selected", el.checked);
        });
        updateToggleDocsLabel();
    }

    function updateToggleDocsLabel() {
        const docs = Array.from(document.querySelectorAll('input[name="doc_option"]'));
        if (!docs.length) return;
        const allChecked = docs.every((d) => d.checked);
        $("toggleAllDocsBtn").textContent = allChecked ? "لغو انتخاب همه" : "انتخاب همه";
    }

    function buildPresets(analysis) {
        const container = $("presetButtons");
        container.innerHTML = "";
        const caps = analysis.capabilities;
        const presets = [];

        if (caps.has_voice && analysis.ffmpeg_available) {
            presets.push({
                label: "🎙️ فقط ویس",
                apply: () => {
                    setCheckbox("opt_voice_mp3", true);
                    setCheckbox("opt_class_video_mp4", false);
                    setCheckbox("opt_screenshare_only_mp4", false);
                    setCheckbox("opt_webcam_mp4", false);
                    setAllDocs(false);
                    setCheckbox("opt_chat_txt", false);
                },
            });
        }
        if (caps.has_video && analysis.ffmpeg_available) {
            presets.push({
                label: "🎬 فقط ویدیو",
                apply: () => {
                    setCheckbox("opt_voice_mp3", false);
                    setCheckbox("opt_class_video_mp4", true);
                    setCheckbox("opt_screenshare_only_mp4", false);
                    setCheckbox("opt_webcam_mp4", false);
                    setAllDocs(false);
                    setCheckbox("opt_chat_txt", false);
                },
            });
        }
        if (caps.has_documents) {
            presets.push({
                label: "📄 فقط فایل‌ها",
                apply: () => {
                    setCheckbox("opt_voice_mp3", false);
                    setCheckbox("opt_class_video_mp4", false);
                    setCheckbox("opt_screenshare_only_mp4", false);
                    setCheckbox("opt_webcam_mp4", false);
                    setAllDocs(true);
                    setCheckbox("opt_chat_txt", false);
                },
            });
        }
        presets.push({
            label: "⭐ همه موارد اصلی",
            apply: () => {
                setCheckbox("opt_voice_mp3", true);
                setCheckbox("opt_class_video_mp4", true);
                setCheckbox("opt_screenshare_only_mp4", false);
                setCheckbox("opt_webcam_mp4", false);
                setAllDocs(true);
                setCheckbox("opt_chat_txt", true);
            },
        });

        presets.forEach((p) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn btn-ghost btn-sm";
            btn.textContent = p.label;
            btn.addEventListener("click", p.apply);
            container.appendChild(btn);
        });
    }

    // Step 2 -> Process
    async function handleProcess() {
        if (!state.analysis) return;
        $("step2Error").classList.add("hidden");

        const docIds = Array.from(document.querySelectorAll('input[name="doc_option"]:checked'))
            .map((el) => el.dataset.docId);

        const options = {
            output_name: $("outputNameInput").value.trim() || state.analysis.session_name,
            voice_mp3: Boolean($("opt_voice_mp3") && $("opt_voice_mp3").checked),
            class_video_mp4: Boolean($("opt_class_video_mp4") && $("opt_class_video_mp4").checked),
            screenshare_only_mp4: Boolean($("opt_screenshare_only_mp4") && $("opt_screenshare_only_mp4").checked),
            webcam_mp4: Boolean($("opt_webcam_mp4") && $("opt_webcam_mp4").checked),
            document_ids: docIds,
            chat_txt: Boolean($("opt_chat_txt") && $("opt_chat_txt").checked),
            include_raw_zip: Boolean($("opt_raw_zip") && $("opt_raw_zip").checked),
            video_quality: $("videoQualitySelect").value,
            audio_bitrate: $("audioBitrateSelect").value,
            auto_clean_cache: $("autoCleanCacheCheck").checked,
        };

        const anythingSelected =
            options.voice_mp3 ||
            options.class_video_mp4 ||
            options.screenshare_only_mp4 ||
            options.webcam_mp4 ||
            options.document_ids.length > 0 ||
            options.chat_txt ||
            options.include_raw_zip;

        if (!anythingSelected) {
            $("step2Error").textContent = "لطفاً حداقل یک مورد را برای استخراج انتخاب کنید.";
            $("step2Error").classList.remove("hidden");
            return;
        }

        $("processBtn").disabled = true;
        $("step2Progress").classList.remove("hidden");
        $("step2ProgressMsg").textContent = "در حال شروع پردازش...";
        $("step2ProgressPct").textContent = "5%";
        $("step2ProgressFill").style.width = "5%";

        try {
            const resp = await apiPost("/api/process", {
                session_key: state.analysis.session_key,
                options,
            });
            pollJob(resp.job_id, {
                onUpdate: (job) => {
                    $("step2ProgressMsg").textContent = job.message;
                    $("step2ProgressPct").textContent = `${Math.round(job.progress)}%`;
                    $("step2ProgressFill").style.width = `${Math.max(5, Math.min(100, job.progress))}%`;
                },
                onDone: (result) => {
                    $("processBtn").disabled = false;
                    $("step2Progress").classList.add("hidden");
                    openStep3(result);
                },
                onError: (errMsg) => {
                    $("processBtn").disabled = false;
                    $("step2Progress").classList.add("hidden");
                    $("step2Error").textContent = errMsg;
                    $("step2Error").classList.remove("hidden");
                },
            });
        } catch (err) {
            $("processBtn").disabled = false;
            $("step2Progress").classList.add("hidden");
            $("step2Error").textContent = err.message;
            $("step2Error").classList.remove("hidden");
        }
    }

    // Inline Media Preview
    function openPreview(item) {
        const box = $("mediaPreviewBox");
        const container = $("previewContainer");
        $("previewTitle").textContent = `پخش پیش‌نمایش: ${item.label}`;
        const url = `/api/preview?file=${encodeURIComponent(item.path)}`;
        const lower = (item.name || "").toLowerCase();

        if (lower.endsWith(".mp3") || lower.endsWith(".m4a") || lower.endsWith(".wav")) {
            container.innerHTML = `<audio controls autoplay src="${url}"></audio>`;
        } else if (lower.endsWith(".mp4") || lower.endsWith(".webm")) {
            container.innerHTML = `<video controls autoplay playsinline src="${url}"></video>`;
        } else {
            return;
        }
        box.classList.remove("hidden");
        box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    function closePreview() {
        $("mediaPreviewBox").classList.add("hidden");
        $("previewContainer").innerHTML = "";
    }

    $("closePreviewBtn").addEventListener("click", closePreview);

    // Step 3: Show Ready Outputs
    function openStep3(result) {
        closePreview();
        state.outputDir = result.output_dir;
        $("outputFolderPath").textContent = result.output_dir;
        $("cacheCleanedNote").classList.toggle("hidden", !result.cache_cleaned);

        const topActions = $("resultTopActions");
        topActions.innerHTML = "";

        if (result.bundle) {
            const dlAll = document.createElement("a");
            dlAll.className = "btn btn-success";
            dlAll.href = `/api/download?file=${encodeURIComponent(result.bundle.path)}`;
            dlAll.textContent = `📦 دانلود یکجای همه خروجی‌ها (${formatBytes(result.bundle.size)})`;
            topActions.appendChild(dlAll);
        }

        const openDirBtn = document.createElement("button");
        openDirBtn.type = "button";
        openDirBtn.className = "btn btn-secondary";
        openDirBtn.textContent = "📂 باز کردن پوشه خروجی در سیستم";
        openDirBtn.addEventListener("click", async () => {
            try {
                await apiPost("/api/open-folder", { path: result.output_dir });
            } catch (err) {
                alert(err.message);
            }
        });
        topActions.appendChild(openDirBtn);

        const list = $("outputsList");
        list.innerHTML = "";
        (result.outputs || []).forEach((item) => {
            const lower = (item.name || "").toLowerCase();
            const canPreview = lower.endsWith(".mp3") || lower.endsWith(".mp4") || lower.endsWith(".m4a") || lower.endsWith(".wav");

            const row = document.createElement("div");
            row.className = "output-item";
            row.innerHTML = `
                <div>
                    <div class="output-item-name">${escapeHtml(item.label)}</div>
                    <div class="output-item-sub" dir="ltr">${escapeHtml(item.name)} • ${formatBytes(item.size)}</div>
                </div>
                <div class="output-item-actions">
                    ${canPreview ? '<button class="btn btn-secondary btn-sm preview-btn" type="button">▶ پخش</button>' : ""}
                    <a class="btn btn-primary btn-sm" href="/api/download?file=${encodeURIComponent(item.path)}">دانلود</a>
                </div>
            `;
            if (canPreview) {
                row.querySelector(".preview-btn").addEventListener("click", () => openPreview(item));
            }
            list.appendChild(row);
        });

        setStep(3);
    }

    // Wire Events
    $("fetchBtn").addEventListener("click", handleFetchUrl);
    $("urlInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") handleFetchUrl();
    });

    $("refreshRecentBtn").addEventListener("click", () => renderRecentZips("recentZipsList"));
    $("checkDownloadsAfterAuthBtn").addEventListener("click", () => {
        $("authRecentWrapper").classList.remove("hidden");
        renderRecentZips("authRecentList");
    });
    $("authRefreshBtn").addEventListener("click", () => renderRecentZips("authRecentList"));

    const dropzone = $("dropzone");
    const zipInput = $("zipFileInput");
    dropzone.addEventListener("click", () => zipInput.click());
    zipInput.addEventListener("change", () => {
        if (zipInput.files && zipInput.files[0]) {
            uploadZipFile(zipInput.files[0]);
            zipInput.value = "";
        }
    });
    dropzone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropzone.classList.remove("dragover");
        if (e.dataTransfer.files && e.dataTransfer.files[0]) {
            uploadZipFile(e.dataTransfer.files[0]);
        }
    });

    $("toggleAllDocsBtn").addEventListener("click", () => {
        const docs = Array.from(document.querySelectorAll('input[name="doc_option"]'));
        const allChecked = docs.every((d) => d.checked);
        setAllDocs(!allChecked);
    });

    $("docsOptionsList").addEventListener("change", (e) => {
        if (e.target && e.target.name === "doc_option") {
            updateToggleDocsLabel();
        }
    });

    $("processBtn").addEventListener("click", handleProcess);
    $("backToStep1Btn").addEventListener("click", () => setStep(1));
    $("backToStep2Btn").addEventListener("click", () => {
        closePreview();
        setStep(2);
    });
    $("startOverBtn").addEventListener("click", () => {
        closePreview();
        state.analysis = null;
        resetStep1Alerts();
        setStep(1);
    });

    // Init
    initTheme();
    loadEnvStatus();
    refreshStorage();
})();
