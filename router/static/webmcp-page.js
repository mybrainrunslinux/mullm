(function () {
  "use strict";
  const bridge = window.MullmWebMCP.createBridge(window);
  const enable = document.getElementById("enable-tools");
  const disable = document.getElementById("disable-tools");
  const status = document.getElementById("bridge-status");
  const output = document.getElementById("tool-output");
  const preview = document.getElementById("preview-tools");
  const consent = document.getElementById("consent");
  let previewGeneration = 0;
  let controlGeneration = 0;
  let enabling = false;
  document.getElementById("api-status").textContent = bridge.availability;

  function update() {
    enable.disabled = !bridge.supported || bridge.enabled || enabling || !consent.checked;
    disable.disabled = !bridge.enabled && !enabling;
    preview.disabled = !bridge.enabled;
    consent.disabled = bridge.enabled || enabling;
  }
  consent.addEventListener("change", update);
  enable.addEventListener("click", async () => {
    const generation = ++controlGeneration;
    enabling = true;
    update();
    status.textContent = "Registering the three reviewed tools…";
    try {
      await bridge.enable();
      if (generation === controlGeneration) status.textContent = "Enabled for this page. Three read-only tools are available to your browser agent.";
    } catch (error) {
      if (generation === controlGeneration) status.textContent = `Tools remain disabled. ${error.message}`;
    } finally {
      if (generation === controlGeneration) { enabling = false; update(); }
    }
  });
  disable.addEventListener("click", () => {
    controlGeneration += 1;
    enabling = false;
    previewGeneration += 1;
    bridge.disable();
    consent.checked = false;
    output.textContent = "No result displayed.";
    status.textContent = "Disabled. Pending reads were cancelled and the registrations were revoked.";
    update();
  });
  window.addEventListener("pagehide", () => {
    controlGeneration += 1;
    enabling = false;
    previewGeneration += 1;
    bridge.disable();
    consent.checked = false;
    output.textContent = "No result displayed.";
    status.textContent = "Disabled. Enable tools again to resume.";
    update();
  });

  document.getElementById("preview-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const generation = ++previewGeneration;
    const name = document.getElementById("tool-name").value;
    const args = name === "mullm_inspect_factory_run"
      ? { run_id: document.getElementById("run-id").value.trim() } : {};
    output.textContent = "Reading…";
    try {
      const result = await bridge.preview(name, args);
      if (bridge.enabled && generation === previewGeneration) output.textContent = JSON.stringify(result, null, 2);
    } catch (error) {
      if (bridge.enabled && generation === previewGeneration) output.textContent = `Read failed: ${error.message}`;
    }
  });
  const toolName = document.getElementById("tool-name");
  toolName.addEventListener("change", () => {
    document.getElementById("run-id-field").hidden = toolName.value !== "mullm_inspect_factory_run";
  });
  update();
})();
