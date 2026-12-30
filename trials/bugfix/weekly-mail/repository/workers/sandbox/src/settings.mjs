// What holds for a customer who has set nothing.
const DEFAULTS = {
  language: "en",
  mail: {
    weekly: true,
    topics: ["payments"],
    quiet: { from: 22, to: 7 },
  },
};

function merge(target, changes) {
  for (const [name, value] of Object.entries(changes)) {
    if (value !== null && typeof value === "object" && !Array.isArray(value)) {
      merge(target[name], value);
    } else {
      target[name] = value;
    }
  }
  return target;
}

/** All settings of a customer: what they have set, and the defaults for the rest. */
export function settingsOf(customer) {
  return merge({ ...DEFAULTS }, customer.settings ?? {});
}

/** Has these settings follow one more topic. */
export function follow(settings, topic) {
  if (!settings.mail.topics.includes(topic)) {
    settings.mail.topics.push(topic);
  }
  return settings;
}
