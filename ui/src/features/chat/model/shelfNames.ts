const WORDS = 'benems-chat-words:'

export const shelfName = (userId: string) => `benems-chat:${userId}`
export const searchShelfName = (userId: string) => `${WORDS}${userId}`
export const isWordShelf = (name: string) => name.startsWith(WORDS)
