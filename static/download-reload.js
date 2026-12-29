(() => {
    const filenameFromDisposition = (disposition) => {
        const encodedMatch = disposition.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);

        if (encodedMatch) {
            try {
                return decodeURIComponent(encodedMatch[1].trim().replace(/^"|"$/g, ""));
            } catch (error) {
                console.error("Could not decode the downloaded filename.", error);
            }
        }

        const plainMatch = disposition.match(/filename\s*=\s*(?:"([^"]+)"|([^;]+))/i);
        return plainMatch ? (plainMatch[1] || plainMatch[2]).trim() : "download";
    };

    document.addEventListener("click", async (event) => {
        const control = event.target.closest(
            "a[data-download-reload], button[data-download-reload]"
        );
        const downloadUrl = control
            ? (
                control instanceof HTMLAnchorElement
                    ? control.href
                    : control.dataset.downloadUrl
            )
            : null;

        if (
            !control ||
            !downloadUrl ||
            event.button !== 0 ||
            event.metaKey ||
            event.ctrlKey ||
            event.shiftKey ||
            event.altKey ||
            (control.target && control.target !== "_self") ||
            new URL(downloadUrl, window.location.href).origin !== window.location.origin
        ) {
            return;
        }

        event.preventDefault();

        if (control.getAttribute("aria-busy") === "true") {
            return;
        }

        control.setAttribute("aria-busy", "true");

        try {
            const response = await fetch(downloadUrl, {
                credentials: "same-origin"
            });

            if (!response.ok) {
                throw new Error(`Download request failed with status ${response.status}.`);
            }

            const disposition = response.headers.get("Content-Disposition") || "";

            if (!/attachment/i.test(disposition)) {
                window.location.assign(response.url);
                return;
            }

            const blob = await response.blob();
            const objectUrl = URL.createObjectURL(blob);
            const downloadLink = document.createElement("a");

            downloadLink.href = objectUrl;
            downloadLink.download = filenameFromDisposition(disposition);
            downloadLink.hidden = true;
            document.body.appendChild(downloadLink);
            downloadLink.click();
            downloadLink.remove();

            window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60000);
            window.setTimeout(() => window.location.reload(), 750);
        } catch (error) {
            console.error("Unable to download the requested file.", error);
            window.alert("Download failed. Please try again.");
        } finally {
            control.removeAttribute("aria-busy");
        }
    });
})();
