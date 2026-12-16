# Isolated SIP and RTP design

The workstation has no verified Asterisk or Linux guest runtime. The proof of concept remains at the design stage. Browser voice continues on the existing local port.

~~~mermaid
flowchart LR
    Phone[Local softphone] <-->|SIP registration and call setup| PBX[Asterisk PJSIP]
    Phone <-->|RTP media frames| PBX
    PBX <-->|External Media slin16| Bridge[Local PCM bridge]
    Bridge --> Voice[VoiceOps VAD and STT]
    Voice --> Agent[Agent and confirmation]
    Agent --> Piper[Piper speech]
    Piper --> Bridge
~~~

Put the softphone, Asterisk, and bridge in one isolated Linux VM or namespace. Register one fictional PJSIP extension and route it only to the agent. Use ARI External Media with the Asterisk media WebSocket driver and slin16 where the selected release supports it. Terminate SIP and RTP in Asterisk. Keep the media adapter private and translate between the voice protocol and 16 kHz mono frames. [Asterisk media WebSocket](https://docs.asterisk.org/Configuration/Channel-Drivers/WebSocket/) · [AudioSocket option](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/)

Map each call to one VoiceOps session. Use a bounded jitter buffer, cancel TTS on barge-in, and discard old turn IDs. On SIP hangup, release all media state and close the session. The proof-of-concept checklist covers registration, two-way audio, interruption, teardown and isolated approval. The lab uses a single local extension and no public trunk.
