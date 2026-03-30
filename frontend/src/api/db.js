// tidb_crud.js
import axios from 'axios';

const API_URL = "http://192.168.11.246:8000"; 

// --- HELPER ---
async function api(url, method, data = null, params = null) {
    try {
        const response = await axios({
            method,
            url: `${API_URL}${url}`,
            data,
            params,
            headers: { "Content-Type": "application/json" }
        });
        return response.data;
    } catch (error) {
        // Propagate error to caller for handling in UI
        throw error.response ? error.response.data : error;
    }
}

// --- DATABASE METHODS ---
const dbs = {

    // 1. COLLECTION MANAGEMENT
    // ------------------------
    addCollection: (name) => 
        api(`/collections/${name}`, "POST"),

    readCollection: (name, limit = 100) => 
        api(`/collections/${name}`, "GET", null, { limit }),

    deleteCollection: (name) => 
        api(`/collections/${name}`, "DELETE"),


    // 2. DOCUMENT CRUD
    // ----------------
    addAutoIdDocument: (collection, data) => 
        api(`/doc/${collection}`, "POST", data),
    
    addDocument: (collection, docId, data) => 
        api(`/doc/${collection}/${docId}`, "POST", data),

    readDocument: async (collection, docId) => {
        try {
            return await api(`/doc/${collection}/${docId}`, "GET");
        } catch (e) {
            return null; // Return null if not found instead of throwing
        }
    },

    editDocument: (collection, docId, data) => 
        api(`/doc/${collection}/${docId}`, "PATCH", data),

    deleteDocument: (collection, docId) => 
        api(`/doc/${collection}/${docId}`, "DELETE"),


    // 3. SEARCH & QUERY
    // -----------------
    whereCollection: (col, field, op, val, limit = 100) => 
        api(`/query/${col}`, "POST", { 
            filters: [{ field, operator: op, value: val }],
            limit 
        }),

    sortCollection: (col, field, dir = "ASC", limit = 100) => 
        api(`/query/${col}`, "POST", { 
            sort_field: field, 
            sort_direction: dir,
            limit 
        }),

    whereAndSortCollection: (col, fieldW, op, valW, fieldS, dirS = "ASC", limit = 100) => 
        api(`/query/${col}`, "POST", { 
            filters: [{ field: fieldW, operator: op, value: valW }], 
            sort_field: fieldS, 
            sort_direction: dirS,
            limit 
        }),
    
    // Custom complex query
    query: (collection, filters = [], sortField = null, sortDir = "asc", limit = 100) => {
        return api(`/query/${collection}`, "POST", {
            filters,
            sort_field: sortField,
            sort_direction: sortDir,
            limit
        });
    },
    // 4. IMAGE OPERATIONS
    // -------------------
    
    /**
     * Uploads an image file to the server
     * @param {File} file - The file object from an <input type="file">
     */

    uploadImage: async (file) => {
        const formData = new FormData();
        formData.append("file", file);

        try {
            const response = await axios.post(`${API_URL}/images/upload`, formData, {
                headers: {
                    "Content-Type": "multipart/form-data",
                },
            });
            return response.data; // Returns { status, id, url }
        } catch (error) {
            throw error.response ? error.response.data : error;
        }
    },
};

export default dbs;