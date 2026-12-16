const TARGET_RATE = 16000
const FRAME_LENGTH = 320

class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super()
    this.ratio = sampleRate / TARGET_RATE
    this.filled = 0
    this.area = 0
    this.offset = 0
    this.frame = new Int16Array(FRAME_LENGTH)
  }

  pushSample(value, frameTime) {
    const bounded = Math.max(-1, Math.min(1, value))
    this.frame[this.offset++] = bounded * (bounded < 0 ? 32768 : 32767)
    if (this.offset === FRAME_LENGTH) {
      this.port.postMessage({ pcm: this.frame.buffer, contextTime: frameTime }, [this.frame.buffer])
      this.frame = new Int16Array(FRAME_LENGTH)
      this.offset = 0
    }
  }

  process(inputs) {
    const channel = inputs[0]?.[0]
    if (!channel) return true
    const frameTime = (currentFrame + channel.length) / sampleRate
    for (const sample of channel) {
      let remaining = 1
      while (remaining > 1e-9) {
        const portion = Math.min(remaining, this.ratio - this.filled)
        this.area += portion * sample
        this.filled += portion
        remaining -= portion
        if (this.filled >= this.ratio - 1e-9) {
          this.pushSample(this.area / this.ratio, frameTime)
          this.filled = 0
          this.area = 0
        }
      }
    }
    return true
  }
}

registerProcessor('voiceops-capture', CaptureProcessor)
