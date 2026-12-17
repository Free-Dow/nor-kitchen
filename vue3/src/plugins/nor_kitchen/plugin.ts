import {VListItem} from "vuetify/components";
import type {TandoorPlugin} from "@/types/Plugins.ts";

// Entry point for the NOR Kitchen recipe chat. The chat itself is served by the
// Django plugin at /nor/ and reuses the signed-in Tandoor session and active space.
const chatEntry = {component: VListItem, prependIcon: 'fa-solid fa-comments', title: 'NOR_Recipe_Chat', href: '/nor/'}

export const plugin: TandoorPlugin = {
    name: 'NOR Kitchen',
    basePath: 'nor_kitchen',
    defaultLocale: import('./locales/en.json'),
    localeFiles: import.meta.glob('./locales/*.json'),
    routes: [],
    navigationDrawer: [chatEntry],
    bottomNavigation: [chatEntry],
    userNavigation: [],
}
