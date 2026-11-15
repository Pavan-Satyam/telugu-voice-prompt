/* Microphone capture: turns the browser's audio into 16 kHz, 16-bit frames of 512 samples (32 ms)
 * and posts each frame with its loudness. Runs on the audio thread. */
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Int16Array(512);
    this.filled = 0;
    this.ratio = sampleRate / 16000;   // 1 when the audio context already runs at 16 kHz
    this.acc = 0; this.sum = 0; this.count = 0; this.energy = 0;
  }
  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    for (let i = 0; i < input.length; i++) {
      this.sum += input[i]; this.count++; this.acc++;
      if (this.acc < this.ratio) continue;              // average the samples that fall into one output sample
      this.acc -= this.ratio;
      const v = Math.max(-1, Math.min(1, this.sum / this.count));
      this.sum = 0; this.count = 0;
      this.frame[this.filled++] = v < 0 ? v * 32768 : v * 32767;
      this.energy += v * v;
      if (this.filled === 512) {
        const pcm = this.frame.slice(0).buffer;
        this.port.postMessage({ pcm, rms: Math.sqrt(this.energy / 512) }, [pcm]);
        this.filled = 0; this.energy = 0;
      }
    }
    return true;
  }
}
registerProcessor("capture", Capture);
