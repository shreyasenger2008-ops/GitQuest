import { useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import { setStoredToken } from "../api/client";

export function AuthCallbackPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  useEffect(() => {
    const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const token = hashParams.get("token") || searchParams.get("token");
    if (token) {
      setStoredToken(token);
      queryClient.invalidateQueries({ queryKey: ["auth-me"] });
    }
    window.history.replaceState(null, "", "/");
    navigate("/", { replace: true });
  }, [navigate, queryClient, searchParams]);

  return (
    <div className="py-16 text-center text-sm text-slate-500">
      Completing GitHub sign-in...
    </div>
  );
}
