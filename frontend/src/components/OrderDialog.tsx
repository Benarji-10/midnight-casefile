import { useEffect, useState, type FormEvent } from "react";
import { MessageCircleQuestion, Send } from "lucide-react";
import type { ExpertView, OfficerId, OfficerView, SuspectView, Tactic, UiCommand } from "../types";
import { cx, TACTIC_LABELS } from "../lib/format";
import { Avatar } from "./Avatar";
import { Modal } from "./Modal";

export interface OrderPreset {
  mode: "order" | "ask";
  officer?: OfficerId;
  target?: string;
}

interface OrderDialogProps {
  preset: OrderPreset | null;
  officers: OfficerView[];
  suspects: SuspectView[];
  experts: ExpertView[];
  onClose: () => void;
  onSubmit: (command: UiCommand) => Promise<boolean>;
}

const TACTICS: (Tactic | "")[] = ["", "empathy", "rapport", "pressure", "evidence"];

/** Send an officer after someone (an order) or ask an officer what they make of things (a question). */
export function OrderDialog({ preset, officers, suspects, experts, onClose, onSubmit }: OrderDialogProps) {
  const [officer, setOfficer] = useState<OfficerId>("hero");
  const [target, setTarget] = useState("");
  const [objective, setObjective] = useState("");
  const [tactic, setTactic] = useState<Tactic | "">("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!preset) return;
    setOfficer(preset.officer ?? "hero");
    setTarget(preset.target ?? "");
    setObjective("");
    setTactic("");
    setQuestion("");
    setBusy(false);
  }, [preset]);

  if (!preset) return null;
  const ask = preset.mode === "ask";
  const chosen = officers.find((o) => o.id === officer);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    let command: UiCommand;
    if (ask) {
      const text = question.trim();
      if (!text) return;
      command = { type: "question", officer, text: `${chosen?.first_name ?? "Aryan"}, ${text}` };
    } else {
      if (!target) return;
      command = { type: "order", officer, target, objective: objective.trim(), tactic: tactic || null };
    }
    setBusy(true);
    const ok = await onSubmit(command);
    setBusy(false);
    if (ok) onClose();
  };

  return (
    <Modal
      open
      kicker={ask ? "Ask your squad" : "New order"}
      title={ask ? "What do you want to know?" : "Who should they go after?"}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" form="order-form" className="btn btn-accent" disabled={busy || (ask ? !question.trim() : !target)}>
            {ask ? <MessageCircleQuestion size={16} /> : <Send size={16} />} {ask ? "Ask" : "Send the order"}
          </button>
        </>
      }
    >
      <form id="order-form" className="form" onSubmit={submit}>
        <fieldset className="field">
          <legend>Officer</legend>
          <div className="segmented">
            {officers.map((o) => (
              <button
                key={o.id}
                type="button"
                className={cx("seg", officer === o.id && "seg-on")}
                onClick={() => setOfficer(o.id)}
                aria-pressed={officer === o.id}
              >
                <Avatar name={o.name} color={o.color} size={22} /> {o.first_name}
                {o.status === "busy" && <span className="muted small"> · busy</span>}
              </button>
            ))}
          </div>
          {!ask && chosen?.status === "busy" && (
            <p className="hint">{chosen.first_name} will wrap up the current scene and take your order next.</p>
          )}
        </fieldset>

        {ask ? (
          <label className="field">
            <span>Your question</span>
            <textarea
              rows={3}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="What did Tara say about the cameras? Who do you suspect?"
              maxLength={300}
            />
          </label>
        ) : (
          <>
            <label className="field">
              <span>Talk to</span>
              <select value={target} onChange={(e) => setTarget(e.target.value)} required>
                <option value="" disabled>
                  Choose someone…
                </option>
                <optgroup label="Suspects">
                  {suspects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} · {s.role}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Experts on call">
                  {experts.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name} · {x.role}
                    </option>
                  ))}
                </optgroup>
              </select>
            </label>
            <label className="field">
              <span>Find out (optional)</span>
              <textarea
                rows={2}
                value={objective}
                onChange={(e) => setObjective(e.target.value)}
                placeholder="Where were they at two in the morning? Who had the keys?"
                maxLength={240}
              />
            </label>
            <label className="field">
              <span>Approach</span>
              <select value={tactic} onChange={(e) => setTactic(e.target.value as Tactic | "")}>
                {TACTICS.map((t) => (
                  <option key={t || "default"} value={t}>
                    {t ? TACTIC_LABELS[t] : "Officer's own style"}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
      </form>
    </Modal>
  );
}
