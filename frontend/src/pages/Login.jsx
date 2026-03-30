import { useState, useEffect } from "react";
import { Eye, EyeOff, ArrowRight, Home } from "lucide-react";
import dbs from "../api/db"
const BRAND = "#037ffc";

export default function StayyInnLogin() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [hasStored, setHasStored] = useState(false);

  useEffect(() => {
    const stored = localStorage.getItem("lastUsername");
    if (stored) { setUsername(stored); setHasStored(true); }
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (username) localStorage.setItem("lastUsername", username);
    const user = await dbs.readDocument("users", username);
    if (user) {
      if (user.password === password) {
        alert(`Signed in as "${username}"`);
      } else {
        alert("Invalid username or password");
      }

    } else {
      alert("Invalid username or password");
    }
 

  };

  const switchAccount = () => {
    localStorage.removeItem("lastUsername");
    setUsername(""); setPassword(""); setHasStored(false);
  };

  const canSubmit = username.trim() && password.trim();

  return (
    <div
      className="h-screen w-screen flex items-center justify-center overflow-hidden p-4"
      style={{
        background: "linear-gradient(135deg, #eef6ff 0%, #f8faff 55%, #f3eeff 100%)",
      }}
    >
      {/* Blobs */}
      <div className="absolute pointer-events-none" style={{ top: "-15%", left: "-10%", width: 500, height: 500, borderRadius: "50%", background: `radial-gradient(circle, ${BRAND}18, transparent 65%)` }} />
      <div className="absolute pointer-events-none" style={{ bottom: "-15%", right: "-10%", width: 420, height: 420, borderRadius: "50%", background: "radial-gradient(circle, #c4b5fd22, transparent 65%)" }} />

      {/* Card */}
      <div
        className="relative z-10 w-full max-w-[360px] rounded-2xl overflow-hidden"
        style={{
          background: "rgba(255,255,255,0.93)",
          backdropFilter: "blur(24px)",
          WebkitBackdropFilter: "blur(24px)",
          border: "1px solid rgba(226,232,240,0.9)",
          boxShadow: "0 8px 40px -8px rgba(3,127,252,0.14), 0 1px 4px rgba(0,0,0,0.04)",
        }}
      >
        {/* Header */}
        <div className="px-8 pt-7 pb-6 border-b border-slate-100 flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-xl flex items-center justify-center shrink-0" style={{ background: BRAND }}>
            <Home size={15} color="#fff" strokeWidth={2.2} />
          </div>
          <span className="text-base font-bold tracking-tight text-slate-800">StayyInn</span>
        </div>

        {/* Body */}
        <form onSubmit={handleSubmit} className="px-8 py-7 flex flex-col gap-5">
          {/* Title */}
          <div>
            <h1 className="text-xl font-semibold text-slate-800">
              {hasStored ? "Welcome back 👋" : "Sign in"}
            </h1>
            <p className="text-xs text-slate-400 mt-1">
              {hasStored ? `Continuing as ${username}` : "Enter your credentials to continue"}
            </p>
          </div>

          {/* Fields */}
          <div className="flex flex-col gap-3">
            {/* Username — hidden if stored */}
            {!hasStored && (
              <div className="flex flex-col gap-1">
                <label className="text-[10px] font-semibold text-slate-400 uppercase tracking-widest">
                  Username
                </label>
                <input
                  autoFocus
                  type="text"
                  value={username}
                  onChange={e => setUsername(e.target.value)}
                  placeholder="Enter your username"
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5
                    text-sm text-slate-800 placeholder:text-slate-300 outline-none
                    focus:border-blue-400 focus:ring-4 focus:ring-blue-50 transition-all duration-200"
                />
              </div>
            )}

            {/* Password */}
            <div className="flex flex-col gap-1">
              <label className="text-[10px] font-semibold text-slate-400 uppercase tracking-widest">
                Password
              </label>
              <div className="relative">
                <input
                  autoFocus={hasStored}
                  type={showPass ? "text" : "password"}
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  placeholder="••••••••••"
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5
                    text-sm text-slate-800 placeholder:text-slate-300 outline-none
                    focus:border-blue-400 focus:ring-4 focus:ring-blue-50 transition-all duration-200"
                />
                <button
                  type="button"
                  onClick={() => setShowPass(s => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 transition-colors"
                >
                  {showPass ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
            </div>
          </div>

          {/* Forgot */}
          <div className="flex justify-end -mt-2">
            <button
              type="button"
              className="text-[11px] font-medium transition-colors"
              style={{ color: BRAND }}
              onMouseEnter={e => (e.currentTarget.style.color = "#0269d4")}
              onMouseLeave={e => (e.currentTarget.style.color = BRAND)}
            >
              Forgot password?
            </button>
          </div>

          {/* Submit */}
          <button
            type="submit"
            disabled={!canSubmit}
            className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl
              text-white text-sm font-medium tracking-wide transition-all duration-200
              active:scale-[0.98] disabled:cursor-not-allowed cursor-pointer"
            style={{ background: canSubmit ? BRAND : "#a0c8fe" }}
            onMouseEnter={e => { if (canSubmit) e.currentTarget.style.background = "#0269d4"; }}
            onMouseLeave={e => { if (canSubmit) e.currentTarget.style.background = BRAND; }}
          >
            Sign In <ArrowRight size={14} />
          </button>

          {/* Switch account */}
          {hasStored && (
            <div className="text-center">
              <button
                type="button"
                onClick={switchAccount}
                className="text-xs text-slate-400 hover:text-slate-600 transition-colors"
              >
                Not {username}? Switch account
              </button>
            </div>
          )}
        </form>
      </div>
    </div>
  );
}