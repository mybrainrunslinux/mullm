"""Execute actual dictation handlers with Node mocks; no browser or microphone."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

CHAT = Path(__file__).resolve().parents[1] / "router" / "chat.html"
NODE = shutil.which("node")

HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {code, scenario} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
class Element {
  constructor() {
    this.value = ''; this.textContent = ''; this.hidden = false;
    this.disabled = false; this.listeners = {}; this.attributes = {};
    this.events = []; this.classes = new Set();
    this.classList = {add: x => this.classes.add(x), remove: x => this.classes.delete(x)};
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  setAttribute(name, value) { this.attributes[name] = value; }
  dispatchEvent(event) {
    this.events.push(event.type);
    for (const fn of this.listeners[event.type] || []) fn(event);
  }
  click() { this.dispatchEvent({type:'click'}); }
}
const elements = Object.fromEntries(['micBtn','voiceInputStatus','voiceInputPreview'].map(id => [id,new Element()]));
let instance;
class Recognition {
  constructor() {
    if (scenario === 'constructor_failure') throw Error('unavailable');
    instance = this; this.listeners = {}; this.starts = 0; this.stops = 0;
  }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  start() {
    this.starts++;
    if (scenario === 'start_failure') throw Error('permission policy');
  }
  stop() { this.stops++; }
  emit(name, event = {}) { this.listeners[name](event); }
}
const input = new Element();
input.value = ['preserve_draft','chat_switch','partial_error','denied','start_failure'].includes(scenario) ? 'Existing draft' : '';
let sent = 0;
const window = {};
if (scenario !== 'unsupported') window[scenario === 'webkit' ? 'webkitSpeechRecognition' : 'SpeechRecognition'] = Recognition;
const context = vm.createContext({
  window, document: {getElementById: id => elements[id]}, navigator: {language: 'en-GB'},
  input, activeChatId: 12, send: () => { sent++; },
  Event: class { constructor(type) { this.type = type; } }
});
vm.runInContext(code, context);
const mic = elements.micBtn, status = elements.voiceInputStatus, preview = elements.voiceInputPreview;
function results(parts) {
  return {resultIndex: 0, results: parts.map(([text, final]) => {
    const item = [{transcript: text}]; item.isFinal = final; return item;
  })};
}
if (scenario === 'unsupported' || scenario === 'constructor_failure') {
  assert.equal(mic.disabled, true);
  assert.match(status.textContent, /unavailable/);
  assert.equal(window._recognition, undefined);
} else {
  assert.equal(instance.starts, 0); // Nothing asks for a microphone on page load.
  mic.click();
  if (scenario === 'start_failure') {
    assert.match(status.textContent, /could not start/);
    assert.equal(input.value, 'Existing draft');
    mic.click();
    assert.equal(instance.starts, 2);
  } else {
    mic.click();
    assert.equal(instance.starts, 1); // Rapid clicks cannot overlap starts.
    instance.emit('start');
    assert.equal(mic.attributes['aria-pressed'], 'true');
    assert.equal(window._micState().isListening, true);
    if (scenario === 'preserve_draft') {
      instance.emit('result', results([['unfinished', false]]));
      assert.equal(input.value, 'Existing draft');
      assert.equal(preview.textContent, 'unfinished');
      input.value += '\nTyped while listening';
      const final = results([['First sentence.',true],['Second sentence.',true]]);
      instance.emit('result', final);
      instance.emit('result', final);
      instance.emit('end');
      assert.equal(input.value, 'Existing draft\nTyped while listening\nFirst sentence. Second sentence.');
      assert.equal(input.events.filter(x => x === 'input').length, 1);
      instance.emit('end');
      assert.equal(input.events.filter(x => x === 'input').length, 1);
    } else if (scenario === 'chat_switch') {
      instance.emit('result', results([['Private spoken words',true]]));
      context.activeChatId = 99;
      instance.emit('end');
      assert.equal(input.value, 'Existing draft');
      assert.equal(preview.textContent, 'Private spoken words');
      assert.equal(preview.hidden, false);
      assert.match(status.textContent, /Chat changed/);
    } else if (scenario === 'partial_error') {
      instance.emit('result', results([['Final words',true],['unfinished words',false]]));
      instance.emit('error', {error:'network'});
      instance.emit('end');
      assert.equal(input.value, 'Existing draft\nFinal words');
      assert.match(status.textContent, /review.*before sending/);
    } else if (scenario === 'denied') {
      instance.emit('error', {error:'not-allowed'});
      mic.click();
      assert.equal(instance.starts, 1);
      assert.equal(window._micState().isListening, false);
      instance.emit('end');
      assert.equal(input.value, 'Existing draft');
      assert.match(status.textContent, /denied/);
    } else if (scenario === 'interim_only') {
      instance.emit('result', results([['not final',false]]));
      instance.emit('end');
      assert.equal(input.value, '');
      assert.match(status.textContent, /No final speech/);
    } else {
      instance.emit('result', results([['Review these words',true]]));
      assert.equal(input.value, '');
      mic.click();
      mic.click();
      assert.equal(instance.stops, 1);
      instance.emit('end');
      assert.equal(input.value, 'Review these words');
      assert.equal(instance.lang, 'en-GB');
      assert.match(status.textContent, /Review it, then press Send/);
    }
    assert.equal(window._micState().isListening, false);
    assert.equal(mic.attributes['aria-pressed'], 'false');
  }
}
assert.equal(sent, 0, 'Dictation must never submit the composer');
"""


@pytest.mark.skipif(NODE is None, reason="Node is required for browser-handler mock tests")
@pytest.mark.parametrize("scenario", [
    "draft", "preserve_draft", "chat_switch", "partial_error", "denied",
    "interim_only", "unsupported", "constructor_failure", "start_failure", "webkit",
])
def test_dictation_handlers_preserve_drafts_and_require_submission(scenario):
    html = CHAT.read_text(encoding="utf-8")
    code = html.split("// ── Voice Input", 1)[1].split("// ── Voice Output (TTS)", 1)[0]
    # Strip the decorative remainder of the section marker, retaining actual code.
    code = code.split("\n", 1)[1]
    result = subprocess.run(
        [NODE, "-e", HARNESS], input=json.dumps({"code": code, "scenario": scenario}),
        text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
