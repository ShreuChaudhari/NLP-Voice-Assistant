import React, { useRef, useState } from "react";
import "./App.css";

export default function App() {
  const [recording, setRecording] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [messages, setMessages] = useState([]); // {role:'user'|'assistant', text: '...'}
  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksRef = useRef([]);

  // Utility: choose best mime type
  function chooseMimeType() {
    const types = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/wav"
    ];
    for (const t of types) {
      if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) return t;
    }
    return ""; // let browser pick
  }

  const startRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const mime = chooseMimeType();
      const options = mime ? { mimeType: mime } : undefined;
      const mr = new MediaRecorder(stream, options);

      chunksRef.current = [];

      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };

      mr.onerror = (err) => {
        console.error("MediaRecorder error:", err);
      };

      mr.onstop = async () => {
        const blob = new Blob(chunksRef.current, { type: chunksRef.current[0]?.type || "audio/webm" });

        try {
          if (streamRef.current) {
            streamRef.current.getTracks().forEach((t) => t.stop());
          }
        } catch (e) {
          console.warn("Error stopping tracks:", e);
        }

        setProcessing(true);
        setMessages((m) => [...m, { role: "user", text: "[processing]" }]);

        try {
          const fd = new FormData();
          fd.append("audio", blob, "recording.webm");

          const res = await fetch("http://127.0.0.1:5000/ask", {
            method: "POST",
            body: fd,
          });

          if (!res.ok) throw new Error(`Server returned ${res.status}`);
          const data = await res.json();

          setMessages((prev) => {
            const copy = prev.slice(0, -1); // drop placeholder
            return [
              ...copy,
              { role: "user", text: data.you_said || "[no transcription]" },
              { role: "assistant", text: data.answer || "[no answer]" },
            ];
          });
        } catch (err) {
          console.error("Upload error:", err);
          setMessages((prev) => {
            const copy = prev.slice(0, -1);
            return [...copy, { role: "assistant", text: "⚠️ Error contacting server." }];
          });
        } finally {
          setProcessing(false);
        }
      };

      mediaRecorderRef.current = mr;
      mr.start();
      setRecording(true);
      console.log("Recording started, mime:", options?.mimeType || "default");
    } catch (err) {
      console.error("Could not start recording:", err);
      alert("Could not access microphone. Please allow mic permission and try again.");
      setRecording(false);
      setProcessing(false);
    }
  };

  const stopRecording = () => {
    const mr = mediaRecorderRef.current;
    if (!mr) {
      setRecording(false);
      return;
    }
    if (mr.state === "recording") {
      mr.stop();
      setRecording(false);
      mediaRecorderRef.current = null;
      streamRef.current = null;
    }
  };

  const handleToggle = () => {
    if (processing) return;
    if (recording) {
      stopRecording();
    } else {
      startRecording();
    }
  };

  return (
    <div className="container-centered">
      <div className="chat-box">
        <h1 className="title">🎤 Voice Assistant</h1>

        <div className="messages">
          {messages.length === 0 && (
            <div className="hint">
              Press Start and speak — I will transcribe and respond.
            </div>
          )}
          {messages.map((m, i) => (
            <div
              key={i}
              className={`message ${m.role === "user" ? "user" : "assistant"}`}
            >
              <strong>{m.role === "user" ? "You: " : "Assistant: "}</strong>
              {m.text}
            </div>
          ))}

          {processing && (
            <div className="dots-loader">
              <span></span>
              <span></span>
              <span></span>
            </div>
          )}
        </div>

        <button
          onClick={handleToggle}
          disabled={processing}
          className={`record-btn ${recording ? "active" : ""}`}
        >
          {recording ? "⏹ Stop Recording" : "🎙 Start Recording"}
        </button>
      </div>
    </div>
  );
}
