export interface Session {
  id: string;
  /** Milliseconds since 1970. */
  startedAt: number;
}

/** The age of a session, in milliseconds. */
export function sessionAge(session: Session, now: number): number {
  return now - session.startedAt;
}
