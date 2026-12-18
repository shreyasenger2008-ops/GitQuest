import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

export function AuthCallbackPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  useEffect(() => {
    queryClient.invalidateQueries({ queryKey: ["auth-me"] });
    navigate("/", { replace: true });
  }, [navigate, queryClient]);

  return (
    <div className="py-16 text-center text-sm text-slate-500">
      Completing GitHub sign-in...
    </div>
  );
}
