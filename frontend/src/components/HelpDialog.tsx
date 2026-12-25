import type { Snapshot } from "../types";
import { Modal } from "./Modal";

/** How to run the squad, with examples built from this case's own cast. */
export function HelpDialog({ open, snap, onClose }: { open: boolean; snap: Snapshot; onClose: () => void }) {
  const [s1, s2] = snap.suspects;
  const expert = snap.experts[0];
  const keys = snap.suspects.map((s) => s.dtmf).filter(Boolean);
  const officer = (id: string, fallback: string) => snap.officers.find((o) => o.id === id)?.name ?? fallback;
  const examples: [string, string][] = [
    [`Meera, talk to ${s1?.first_name ?? "the guard"}. Go easy on them.`, "An order. Meera finishes her current exchange and goes."],
    [
      expert ? `Kabir, check with ${expert.first_name} about the logs.` : "Kabir, check the logs.",
      "Send someone to an expert for records, footage or lab work.",
    ],
    ["Status?", "Aryan sums up where the case stands. “Kabir, how's it going?” asks Kabir."],
    [`Aryan, what do you make of ${s2?.first_name ?? s1?.first_name ?? "them"}?`, "Ask an officer a question."],
    ["Patch me into Meera.", "Your headset follows Meera's conversations (you can also press Listen)."],
    [`I think it's ${s1?.first_name ?? "…"}.`, "Lock in your call. You can change it until the arrest."],
    ["Pass the tip to Aryan.", "Forward the anonymous text that lands on your phone."],
    ["Wrap it up. / Go ahead.", "Close the case now, then send Aryan in to arrest."],
    ["Pause. / Resume.", "Freeze the whole investigation (and the last-call clock)."],
  ];
  return (
    <Modal open={open} kicker="How to play" title={`You are ${snap.session.chief_name}, the commanding officer`} onClose={onClose} wide>
      <div className="help">
        <p>
          {officer("hero", "Aryan")} leads the case with {officer("meera", "Meera")} and {officer("kabir", "Kabir")}. They question
          suspects, consult experts, compare notes and report back on their own. You watch every conversation as it happens, listen in
          on one officer at a time, and step in whenever you like. Your job: work out who did it before Aryan makes the arrest.
        </p>
        <h3>Say or type</h3>
        <ul className="help-examples">
          {examples.map(([say, what]) => (
            <li key={say}>
              <code>{say}</code>
              <span>{what}</span>
            </li>
          ))}
        </ul>
        <h3>On the phone keypad</h3>
        <ul className="help-keys">
          <li>
            <kbd>7</kbd> <kbd>8</kbd> <kbd>9</kbd> listen to Meera, Kabir or Aryan
          </li>
          <li>
            <kbd>0</kbd> status update
          </li>
          <li>
            {keys.length ? (
              <>
                <kbd>{keys[0]}</kbd>–<kbd>{keys[keys.length - 1]}</kbd>
              </>
            ) : (
              <kbd>1</kbd>
            )}{" "}
            hear a suspect's card
          </li>
          <li>
            <kbd>*</kbd> then a suspect's key, then <kbd>#</kbd> to lock in your call
          </li>
          <li>
            <kbd>#</kbd> pause or resume
          </li>
        </ul>
        <h3>Scoring</h3>
        <p>
          A correct call scores 50, plus up to 40 more the earlier you lock it in (measured by how much of the key evidence the squad
          had found), plus 10 if you called it before the last-call window. 90+ is rank S. A wrong call scores nothing.
        </p>
      </div>
    </Modal>
  );
}
