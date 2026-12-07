import { randomUUID } from "node:crypto";
interface Profile {
  isPersistent(): boolean;
}
export type Purpose =
  "history" | "workspace" | "ai" | "observation" | "memory" | "learning";
export class PrivacyPolicy<T extends Profile> {
  private normal: T;
  private privateProfiles = new WeakSet<T>();
  constructor(normal: T) {
    if (!normal.isPersistent())
      throw Error("Expected a persistent normal profile");
    this.normal = normal;
  }
  registerPrivate(profile: T) {
    if (profile.isPersistent() || this.privateProfiles.has(profile))
      throw Error("Invalid private profile");
    this.privateProfiles.add(profile);
  }
  revoke(profile: T) {
    this.privateProfiles.delete(profile);
  }
  scope(profile: T) {
    if (profile === this.normal && profile.isPersistent()) return "normal";
    if (this.privateProfiles.has(profile) && !profile.isPersistent())
      return "private";
    return "unknown";
  }
  permits(profile: T, purpose: Purpose, authorized: boolean) {
    return (
      authorized === true &&
      this.scope(profile) === "normal" &&
      (purpose === "history" || purpose === "workspace" || purpose === "ai")
    );
  }
}
interface Ephemeral extends Profile {
  clearData(): Promise<void>;
  clearAuthCache(): Promise<void>;
  clearCache(): Promise<void>;
  clearHostResolverCache(): Promise<void>;
  closeAllConnections(): Promise<void>;
}
export function privatePartition<T extends Ephemeral>(
  factory: (name: string, options: { cache: boolean }) => T,
  policy: PrivacyPolicy<T>,
) {
  const profile = factory("yashna-private-" + randomUUID(), { cache: false });
  policy.registerPrivate(profile);
  let clearing: Promise<void> | undefined;
  return {
    profile,
    clear() {
      if (!clearing) {
        policy.revoke(profile);
        clearing = (async () => {
          const results = await Promise.allSettled([
            profile.closeAllConnections(),
            profile.clearAuthCache(),
            profile.clearHostResolverCache(),
          ]);
          results.push(
            ...(await Promise.allSettled([
              profile.clearData(),
              profile.clearCache(),
            ])),
          );
          if (results.some((r) => r.status === "rejected"))
            throw Error("Private session cleanup incomplete");
        })();
      }
      return clearing;
    },
  };
}
