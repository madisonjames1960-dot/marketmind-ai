"use client";
import { createContext, useContext } from "react";
import type { User } from "@/lib/api";

export const UserCtx = createContext<{ user: User; setUser: (u: User) => void } | null>(null);
export const useUser = () => useContext(UserCtx)!;
