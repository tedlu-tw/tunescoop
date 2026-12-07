// Records the audio the Mac is playing and writes it to standard output, for
// the engine to identify. Uses a Core Audio process tap (macOS 14.2+) on the
// output of every process, without muting it.
//
// Output: one header line, {"samplerate": <Hz>, "channels": 1, "format": "s16le"},
// then mono 16-bit little-endian samples until the process ends. Messages go
// to standard error. The helper exits when standard input closes (its parent
// is gone) or on SIGTERM or SIGINT.
//
// Exit status: 2 macOS too old, 3 tap not created, 4 recording not started,
// 5 output closed, 6 the tap's audio format changed (the header would no
// longer describe the samples; the engine starts the helper again).
//
// Switching the Mac's output (speakers, headphones) and changing a device's
// sample rate do not interrupt the tap: macOS mixes every process into the
// tap's own format. Measured on macOS 26.4, December 2026.
import AVFoundation
import CoreAudio
import Foundation

func message(_ text: String) {
    FileHandle.standardError.write(Data("tunescoop-system-audio: \(text)\n".utf8))
}

func fail(_ status: Int32, _ text: String) -> Never {
    message(text)
    exit(status)
}

@available(macOS 14.2, *)
final class SystemAudioTap {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var deviceID = AudioObjectID(kAudioObjectUnknown)
    private var procID: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "tunescoop.system-audio")
    private let output = FileHandle.standardOutput

    func start() {
        let description = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        description.uuid = UUID()
        description.name = "Tunescoop"
        description.isPrivate = true
        description.muteBehavior = .unmuted

        var status = AudioHardwareCreateProcessTap(description, &tapID)
        guard status == noErr else { fail(3, "could not create the audio tap (\(status))") }

        var streamDescription = AudioStreamBasicDescription()
        var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioTapPropertyFormat,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        status = AudioObjectGetPropertyData(tapID, &address, 0, nil, &size, &streamDescription)
        guard status == noErr, let format = AVAudioFormat(streamDescription: &streamDescription) else {
            fail(3, "could not read the tap's audio format (\(status))")
        }

        let aggregate: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Tunescoop",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [] as [Any],
            kAudioAggregateDeviceTapListKey: [
                [
                    kAudioSubTapUIDKey: description.uuid.uuidString,
                    kAudioSubTapDriftCompensationKey: true,
                ],
            ],
        ]
        status = AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &deviceID)
        guard status == noErr else { fail(4, "could not create the recording device (\(status))") }

        let channels = Int(format.channelCount)
        let interleaved = format.isInterleaved
        status = AudioDeviceCreateIOProcIDWithBlock(&procID, deviceID, queue) { [output] _, input, _, _, _ in
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil),
                  let data = buffer.floatChannelData
            else { return }
            let frames = Int(buffer.frameLength)
            guard frames > 0 else { return }
            var samples = [Int16](repeating: 0, count: frames)
            for i in 0..<frames {
                var sum: Float = 0
                for c in 0..<channels {
                    sum += interleaved ? data[0][i * channels + c] : data[c][i]
                }
                let mono = max(-1, min(1, sum / Float(channels)))
                samples[i] = Int16(mono * Float(Int16.max)).littleEndian
            }
            do {
                try output.write(contentsOf: samples.withUnsafeBufferPointer { Data(buffer: $0) })
            } catch {
                fail(5, "output closed")
            }
        }
        guard status == noErr else { fail(4, "could not set up recording (\(status))") }

        watchFormat(of: format)

        let header = "{\"samplerate\": \(Int(format.sampleRate)), \"channels\": 1, \"format\": \"s16le\"}\n"
        output.write(Data(header.utf8))

        status = AudioDeviceStart(deviceID, procID)
        guard status == noErr else { fail(4, "could not start recording (\(status))") }
    }

    /// Exit if the tap's format stops matching `format`.
    private func watchFormat(of format: AVAudioFormat) {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioTapPropertyFormat,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let tapID = tapID
        AudioObjectAddPropertyListenerBlock(tapID, &address, queue) { _, _ in
            var current = AudioStreamBasicDescription()
            var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioTapPropertyFormat,
                mScope: kAudioObjectPropertyScopeGlobal,
                mElement: kAudioObjectPropertyElementMain
            )
            guard AudioObjectGetPropertyData(tapID, &address, 0, nil, &size, &current) == noErr else { return }
            if current.mSampleRate != format.sampleRate || current.mChannelsPerFrame != format.channelCount {
                fail(6, "the audio format changed")
            }
        }
    }

    func stop() {
        if let procID {
            AudioDeviceStop(deviceID, procID)
            AudioDeviceDestroyIOProcID(deviceID, procID)
        }
        if deviceID != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(deviceID) }
        if tapID != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tapID) }
    }
}

@available(macOS 14.2, *)
func run() -> Never {
    signal(SIGPIPE, SIG_IGN)
    let tap = SystemAudioTap()
    tap.start()

    func finish() -> Never {
        tap.stop()
        exit(0)
    }

    var signalSources: [DispatchSourceSignal] = []
    for sig in [SIGTERM, SIGINT] {
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        source.setEventHandler { finish() }
        source.resume()
        signalSources.append(source)
    }

    // Standard input closing means the engine is gone.
    Thread.detachNewThread {
        while !FileHandle.standardInput.availableData.isEmpty {}
        DispatchQueue.main.async { finish() }
    }

    withExtendedLifetime(signalSources) { dispatchMain() }
}

if #available(macOS 14.2, *) {
    run()
} else {
    fail(2, "recording the Mac's audio needs macOS 14.2 or later")
}
