/**
 * AudioWorkletProcessor that resamples browser AudioContext input (e.g. 48kHz)
 * down to 16kHz 16-bit signed little-endian mono PCM and emits ~40ms chunks.
 */
class Pcm16kProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.chunkSamples = 640; // 40ms @ 16kHz
    this._buffer = new Int16Array(this.chunkSamples);
    this._offset = 0;
    this._fracIndex = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }

    const channel = input[0];
    const ratio = sampleRate / this.targetRate;

    let sumSq = 0;
    for (let i = 0; i < channel.length; i++) {
      sumSq += channel[i] * channel[i];
    }
    const rms = Math.sqrt(sumSq / channel.length);

    while (this._fracIndex < channel.length) {
      const idx = Math.floor(this._fracIndex);
      const nextIdx = Math.min(idx + 1, channel.length - 1);
      const frac = this._fracIndex - idx;
      const sample = channel[idx] * (1 - frac) + channel[nextIdx] * frac;
      const clamped = Math.max(-1, Math.min(1, sample));
      this._buffer[this._offset++] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;

      if (this._offset >= this.chunkSamples) {
        const out = this._buffer.slice(0);
        this.port.postMessage({ pcm: out.buffer, rms }, [out.buffer]);
        this._offset = 0;
      }
      this._fracIndex += ratio;
    }

    this._fracIndex -= channel.length;
    return true;
  }
}

registerProcessor("pcm-16k-processor", Pcm16kProcessor);
